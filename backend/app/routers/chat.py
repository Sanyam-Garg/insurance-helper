from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import ChatMessage, ChatSession, PolicyClause, PolicyVersion
from app.db.session import get_db
from app.rag.qa_service import VerifiedPolicyAnswer, answer_policy_question

router = APIRouter(prefix="/api/chat", tags=["chat"])


class AskRequest(BaseModel):
    version_id: uuid.UUID
    question: str
    session_id: uuid.UUID | None = None


class AskResponse(BaseModel):
    session_id: uuid.UUID
    message_id: uuid.UUID
    question: str
    answer: VerifiedPolicyAnswer


class ChatSessionOut(BaseModel):
    id: uuid.UUID
    version_id: uuid.UUID
    title: str
    created_at: datetime


class ChatMessageOut(BaseModel):
    id: uuid.UUID
    role: str
    content_json: dict
    created_at: datetime


@router.post("/ask", response_model=AskResponse)
async def ask_question(payload: AskRequest, db: AsyncSession = Depends(get_db)) -> AskResponse:
    question = payload.question.strip()
    if not question:
        raise HTTPException(status_code=400, detail="Question cannot be empty.")

    version = await db.get(PolicyVersion, payload.version_id)
    if version is None:
        raise HTTPException(status_code=404, detail="Policy version not found.")
    if version.ingestion_status != "READY":
        raise HTTPException(status_code=400, detail=f"Policy is not ready yet (status: {version.ingestion_status}).")

    previous_question: str | None = None
    if payload.session_id is not None:
        session_obj = await db.get(ChatSession, payload.session_id)
        if session_obj is None or session_obj.version_id != payload.version_id:
            raise HTTPException(status_code=404, detail="Chat session not found for this policy version.")
        prev_msg = (
            await db.execute(
                select(ChatMessage)
                .where(ChatMessage.session_id == session_obj.id, ChatMessage.role == "user")
                .order_by(ChatMessage.created_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if prev_msg is not None:
            previous_question = (prev_msg.content_json or {}).get("question")
    else:
        session_obj = ChatSession(
            version_id=payload.version_id,
            title=question[:80],
        )
        db.add(session_obj)
        await db.flush()

    user_msg = ChatMessage(
        session_id=session_obj.id,
        role="user",
        content_json={"question": question},
    )
    db.add(user_msg)
    await db.flush()

    answer = await answer_policy_question(db, payload.version_id, question, previous_question=previous_question)

    assistant_msg = ChatMessage(
        session_id=session_obj.id,
        role="assistant",
        content_json=answer.model_dump(mode="json"),
    )
    db.add(assistant_msg)
    await db.commit()

    return AskResponse(
        session_id=session_obj.id,
        message_id=assistant_msg.id,
        question=question,
        answer=answer,
    )


@router.get("/sessions/{version_id}", response_model=list[ChatSessionOut])
async def list_chat_sessions(version_id: uuid.UUID, db: AsyncSession = Depends(get_db)) -> list[ChatSessionOut]:
    rows = (
        await db.execute(
            select(ChatSession)
            .where(ChatSession.version_id == version_id)
            .order_by(ChatSession.created_at.desc())
        )
    ).scalars().all()
    return [
        ChatSessionOut(id=r.id, version_id=r.version_id, title=r.title, created_at=r.created_at)
        for r in rows
    ]


@router.get("/sessions/{session_id}/messages", response_model=list[ChatMessageOut])
async def get_session_messages(session_id: uuid.UUID, db: AsyncSession = Depends(get_db)) -> list[ChatMessageOut]:
    session_obj = await db.get(ChatSession, session_id)
    rows = (
        await db.execute(
            select(ChatMessage)
            .where(ChatMessage.session_id == session_id)
            .order_by(ChatMessage.created_at.asc())
        )
    ).scalars().all()

    # Backfill clickable searched_section_refs for older saved messages
    clause_map: dict[str, tuple[int, list[dict]]] = {}
    missing_sec_names: set[str] = set()
    for r in rows:
        if r.role == "assistant":
            cj = r.content_json or {}
            if cj.get("searched_sections") and not cj.get("searched_section_refs"):
                missing_sec_names.update(cj["searched_sections"])

    if session_obj is not None and missing_sec_names:
        clauses = (
            await db.execute(
                select(PolicyClause)
                .where(
                    PolicyClause.version_id == session_obj.version_id,
                    PolicyClause.section_path.in_(list(missing_sec_names)),
                )
                .order_by(PolicyClause.page_start)
            )
        ).scalars().all()
        for cl in clauses:
            if cl.section_path not in clause_map:
                page_boxes = [b for b in (cl.bboxes or []) if b.get("page_number") == cl.page_start]
                clause_map[cl.section_path] = (cl.page_start, page_boxes)

    out: list[ChatMessageOut] = []
    for r in rows:
        cj = dict(r.content_json or {})
        if r.role == "assistant" and cj.get("searched_sections") and not cj.get("searched_section_refs"):
            refs = []
            for sec in cj["searched_sections"]:
                if sec in clause_map:
                    pno, boxes = clause_map[sec]
                    refs.append({"section_path": sec, "page_number": pno, "bboxes": boxes})
            if refs:
                cj["searched_section_refs"] = refs
        out.append(ChatMessageOut(id=r.id, role=r.role, content_json=cj, created_at=r.created_at))
    return out

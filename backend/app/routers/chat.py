from pathlib import Path
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.user import User
from app.schemas.chat import ChatRequest, ChatResponse
from app.auth.dependencies import get_current_user
from app.services.chat_provider import get_chat_provider

router = APIRouter(tags=["Chat"])

PROMPT_PATH = Path(__file__).resolve().parents[3] / "prompts" / "chat_system.md"


def load_system_prompt() -> str:
    """Load the chatbot system prompt from /prompts/chat_system.md."""
    if PROMPT_PATH.exists():
        return PROMPT_PATH.read_text(encoding="utf-8")
    return (
        "You are the MedRoute Assistant. Never give dosing, diagnosis, or "
        "substitution advice; refuse and point to a doctor or pharmacist."
    )


@router.post("/chat", response_model=ChatResponse)
def chat_with_assistant(
    payload: ChatRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """MedRoute assistant endpoint for any logged-in user."""
    message = payload.message.strip()
    if not message:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Message cannot be empty",
        )

    system_prompt = load_system_prompt()
    provider = get_chat_provider()

    try:
        result = provider.generate_reply(
            message=message,
            system_prompt=system_prompt,
            db=db,
            user=current_user,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Chat provider failed: {str(exc)}",
        )

    return ChatResponse(
        reply=result.reply,
        provider=result.provider,
        tools_used=result.tools_used,
    )

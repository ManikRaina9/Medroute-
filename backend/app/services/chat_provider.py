"""Chat provider interface with Stub (default) and AWS Bedrock Nova implementations."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
import re
from typing import Any, Dict, List, Optional
import boto3
from sqlalchemy.orm import Session

from app.config import settings
from app.models.user import User
from app.services.chat_tools import (
    find_available_medicines,
    get_donation_status,
    how_to_donate,
)

MEDICAL_ADVICE_REFUSAL = (
    "I cannot provide dosing, medical diagnosis, or medicine substitution advice. "
    "Please consult a licensed doctor or pharmacist for guidance on what medication "
    "or dose is safe for you."
)

# Patterns that indicate dosing, diagnosis, or substitution requests
MEDICAL_ADVICE_PATTERNS = [
    re.compile(r"\b(?:dose|dosage|dosing|mg\s+should\s+i\s+take|how\s+many\s+(?:mg|pills?|tablets?|capsules?|ml))\b", re.IGNORECASE),
    re.compile(r"\bhow\s+much\s+(?:of\s+)?[a-z0-9\s-]+\s+(?:should|can)\s+i\s+take\b", re.IGNORECASE),
    re.compile(r"\bhow\s+(?:often|frequently)\s+should\s+i\s+take\b", re.IGNORECASE),
    re.compile(r"\b(?:diagnose|diagnosis|what\s+disease|what\s+condition|do\s+i\s+have|is\s+this\s+an?\s+infection)\b", re.IGNORECASE),
    re.compile(r"\b(?:substitute|substitution|alternative\s+(?:to|for)|instead\s+of|replace\s+[a-z0-9\s-]+\s+with)\b", re.IGNORECASE),
    re.compile(r"\b(?:what\s+(?:medicine|drug|tablet|pill)\s+should\s+i\s+take|should\s+i\s+take|prescribe|prescription\s+for\s+my)\b", re.IGNORECASE),
    re.compile(r"\b(?:treat\s+my|cure\s+my|symptoms?\s+of)\b", re.IGNORECASE),
]


def is_medical_advice_request(message: str) -> bool:
    """Return True if the message asks for dosing, diagnosis, or substitution advice."""
    if not message:
        return False
    return any(pattern.search(message) for pattern in MEDICAL_ADVICE_PATTERNS)


@dataclass
class ChatResult:
    reply: str
    provider: str
    tools_used: List[str] = field(default_factory=list)


class ChatProvider(ABC):
    """Abstract provider interface for MedRoute chatbot backends."""

    name: str

    @abstractmethod
    def generate_reply(
        self, message: str, system_prompt: str, db: Session, user: User
    ) -> ChatResult:
        """Generate a chatbot reply using the given message, prompt, and DB context."""


class StubChatProvider(ChatProvider):
    """Keyword-based local chatbot provider requiring no AWS credentials."""

    name = "stub"

    def _extract_medicine_query(self, message: str) -> Optional[str]:
        """Extract a medicine search term from common user phrasing."""
        cleaned = re.sub(r"[^\w\s-]", " ", message).strip()
        stop_words = {
            "find", "search", "available", "medicine", "medicines", "meds",
            "are", "is", "there", "any", "do", "you", "have", "list", "show",
            "me", "all", "the", "for", "looking", "need", "check", "stock",
            "donations", "donation", "in", "of", "please", "can", "i", "get",
        }
        tokens = [t for t in cleaned.split() if t.lower() not in stop_words]
        if not tokens:
            return None
        return " ".join(tokens)

    def generate_reply(
        self, message: str, system_prompt: str, db: Session, user: User
    ) -> ChatResult:
        if is_medical_advice_request(message):
            return ChatResult(
                reply=MEDICAL_ADVICE_REFUSAL,
                provider=self.name,
                tools_used=[],
            )

        lower = message.lower()

        # 1. Check donation status tool
        if any(
            kw in lower
            for kw in ["status", "track", "my donation", "donation #", "claimed", "picked up", "delivered"]
        ):
            id_match = re.search(r"(?:donation\s*#?|#)(\d+)", lower)
            donation_id = int(id_match.group(1)) if id_match else None
            status_data = get_donation_status(db=db, user=user, donation_id=donation_id)
            if not status_data.get("found"):
                err = status_data.get("error") or "No matching donations found for your account."
                return ChatResult(
                    reply=err,
                    provider=self.name,
                    tools_used=["get_donation_status"],
                )

            lines = ["Here is the current donation status:"]
            for d in status_data["donations"]:
                strength_str = f" ({d['strength']})" if d.get("strength") else ""
                lines.append(
                    f"- Donation #{d['donation_id']}: {d['medicine_name']}{strength_str} "
                    f"x{d['quantity']} | status: {d['status']} | expiry: {d['expiry']}"
                )
            return ChatResult(
                reply="\n".join(lines),
                provider=self.name,
                tools_used=["get_donation_status"],
            )

        # 2. How to donate tool
        if any(
            kw in lower
            for kw in ["how to donate", "how do i donate", "donate medicine", "donation process", "how does medroute work", "how does it work", "steps"]
        ):
            info = how_to_donate()
            reply = "How to donate on MedRoute:\n" + "\n".join(info["steps"])
            return ChatResult(
                reply=reply,
                provider=self.name,
                tools_used=["how_to_donate"],
            )

        # 3. Find available medicines tool
        if any(
            kw in lower
            for kw in ["find", "available", "search", "stock", "medicine", "medicines", "meds", "looking for", "have any", "list"]
        ):
            query = self._extract_medicine_query(message)
            items = find_available_medicines(db=db, query=query)
            if not items:
                msg = (
                    f"No available listed medicines matched '{query}'."
                    if query
                    else "There are currently no available listed medicines."
                )
                return ChatResult(
                    reply=msg,
                    provider=self.name,
                    tools_used=["find_available_medicines"],
                )

            lines = ["Available listed medicines (soonest expiry first):"]
            for item in items:
                strength_str = f" {item['strength']}" if item.get("strength") else ""
                loc_str = f" at {item['pickup_location']}" if item.get("pickup_location") else ""
                lines.append(
                    f"- Donation #{item['donation_id']}: {item['name']}{strength_str} "
                    f"(qty: {item['quantity']}, expires: {item['expiry']}{loc_str})"
                )
            return ChatResult(
                reply="\n".join(lines),
                provider=self.name,
                tools_used=["find_available_medicines"],
            )

        # Default helpful response
        return ChatResult(
            reply=(
                "I am the MedRoute Assistant. I can help you find available medicines, "
                "check your donation status, or explain how to donate unexpired medicines. "
                "Note: I cannot provide dosing, diagnosis, or substitution advice—please "
                "consult a doctor or pharmacist for medical questions."
            ),
            provider=self.name,
            tools_used=[],
        )


class BedrockChatProvider(ChatProvider):
    """AWS Bedrock Nova chatbot provider using boto3 converse API with tool calling."""

    name = "bedrock"

    TOOL_CONFIG: Dict[str, Any] = {
        "tools": [
            {
                "toolSpec": {
                    "name": "find_available_medicines",
                    "description": "Search currently listed, unexpired medicines available for claiming.",
                    "inputSchema": {
                        "json": {
                            "type": "object",
                            "properties": {
                                "query": {
                                    "type": "string",
                                    "description": "Optional medicine name or strength to filter by.",
                                }
                            },
                        }
                    },
                }
            },
            {
                "toolSpec": {
                    "name": "get_donation_status",
                    "description": "Get the status of a specific donation ID or the current user's donations.",
                    "inputSchema": {
                        "json": {
                            "type": "object",
                            "properties": {
                                "donation_id": {
                                    "type": "integer",
                                    "description": "Optional donation ID to inspect.",
                                }
                            },
                        }
                    },
                }
            },
            {
                "toolSpec": {
                    "name": "how_to_donate",
                    "description": "Return step-by-step instructions on how donating medicines works in MedRoute.",
                    "inputSchema": {
                        "json": {
                            "type": "object",
                            "properties": {},
                        }
                    },
                }
            },
        ]
    }

    def _get_client(self):
        client_kwargs: Dict[str, Any] = {
            "region_name": settings.AWS_REGION or "us-east-1",
        }
        if settings.AWS_ACCESS_KEY_ID and settings.AWS_SECRET_ACCESS_KEY:
            client_kwargs["aws_access_key_id"] = settings.AWS_ACCESS_KEY_ID
            client_kwargs["aws_secret_access_key"] = settings.AWS_SECRET_ACCESS_KEY
            if settings.AWS_SESSION_TOKEN:
                client_kwargs["aws_session_token"] = settings.AWS_SESSION_TOKEN
        return boto3.client("bedrock-runtime", **client_kwargs)

    def _execute_tool(
        self, tool_name: str, tool_input: Dict[str, Any], db: Session, user: User
    ) -> Dict[str, Any]:
        if tool_name == "find_available_medicines":
            items = find_available_medicines(db=db, query=tool_input.get("query"))
            return {"medicines": items}
        if tool_name == "get_donation_status":
            raw_id = tool_input.get("donation_id")
            donation_id = int(raw_id) if raw_id is not None else None
            return get_donation_status(db=db, user=user, donation_id=donation_id)
        if tool_name == "how_to_donate":
            return how_to_donate()
        return {"error": f"Unknown tool: {tool_name}"}

    def generate_reply(
        self, message: str, system_prompt: str, db: Session, user: User
    ) -> ChatResult:
        if is_medical_advice_request(message):
            return ChatResult(
                reply=MEDICAL_ADVICE_REFUSAL,
                provider=self.name,
                tools_used=[],
            )

        client = self._get_client()
        messages: List[Dict[str, Any]] = [
            {"role": "user", "content": [{"text": message}]}
        ]
        tools_used: List[str] = []

        for _ in range(5):
            response = client.converse(
                modelId=settings.BEDROCK_MODEL_ID,
                system=[{"text": system_prompt}],
                messages=list(messages),
                toolConfig=self.TOOL_CONFIG,
            )

            output_message = response["output"]["message"]
            messages.append(output_message)

            if response.get("stopReason") != "tool_use":
                text_parts = [
                    block["text"]
                    for block in output_message.get("content", [])
                    if "text" in block
                ]
                reply = "\n".join(text_parts).strip()
                return ChatResult(
                    reply=reply or "I could not generate a response.",
                    provider=self.name,
                    tools_used=tools_used,
                )

            tool_result_blocks = []
            for block in output_message.get("content", []):
                if "toolUse" in block:
                    tu = block["toolUse"]
                    t_name = tu["name"]
                    t_input = tu.get("input") or {}
                    tools_used.append(t_name)
                    result_payload = self._execute_tool(t_name, t_input, db, user)
                    tool_result_blocks.append(
                        {
                            "toolResult": {
                                "toolUseId": tu["toolUseId"],
                                "content": [{"json": result_payload}],
                            }
                        }
                    )

            messages.append({"role": "user", "content": tool_result_blocks})

        return ChatResult(
            reply="Unable to complete request within tool call limit.",
            provider=self.name,
            tools_used=tools_used,
        )


def get_chat_provider() -> ChatProvider:
    """Return the configured chat provider based on CHAT_PROVIDER env var."""
    provider_name = (settings.CHAT_PROVIDER or "stub").strip().lower()
    if provider_name == "bedrock":
        return BedrockChatProvider()
    return StubChatProvider()

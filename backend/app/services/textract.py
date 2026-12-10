"""AWS Textract service for MedRoute.

Extracts text from uploaded medicine strip photos using Textract detect_document_text.
Credentials and region are read from environment variables via app.config.settings.
"""

from typing import Any, Dict, List
import boto3
from app.config import settings


def get_textract_client():
    """Build and return a boto3 Textract client configured from environment variables."""
    client_kwargs: Dict[str, Any] = {
        "region_name": settings.AWS_REGION or "us-east-1",
    }
    if settings.AWS_ACCESS_KEY_ID and settings.AWS_SECRET_ACCESS_KEY:
        client_kwargs["aws_access_key_id"] = settings.AWS_ACCESS_KEY_ID
        client_kwargs["aws_secret_access_key"] = settings.AWS_SECRET_ACCESS_KEY
        if settings.AWS_SESSION_TOKEN:
            client_kwargs["aws_session_token"] = settings.AWS_SESSION_TOKEN

    return boto3.client("textract", **client_kwargs)


def extract_text_from_image(image_bytes: bytes) -> List[str]:
    """Call AWS Textract detect_document_text on image bytes.
    
    Returns:
        List of detected text lines in reading order.
    """
    client = get_textract_client()
    response = client.detect_document_text(Document={"Bytes": image_bytes})

    lines: List[str] = []
    blocks = response.get("Blocks", [])
    for block in blocks:
        if block.get("BlockType") == "LINE" and block.get("Text"):
            lines.append(block["Text"].strip())

    return lines

"""Server composition for the approved public catalog and explicit signatures."""
from pathlib import Path

from controlled.email_service import EmailService
from modules.email.catalog import JsonEmailCatalog
from modules.email.signatures import JsonSignatureBindings


def create_email_service():
    root = Path(__file__).resolve().parents[1] / 'service_resources' / 'email'
    return EmailService(JsonEmailCatalog(root / 'catalog.json'),
                        JsonSignatureBindings(root / 'signatures.json'))

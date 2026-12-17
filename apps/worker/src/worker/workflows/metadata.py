"""Metadata schema for DOCBOX documents.

The extraction model fills an ``ExtractedMetadata``; the workflow enriches it
with the DOCBOX document id and writes it back as metadata. Every field is
optional: the model must leave a field empty rather than invent a value.
"""

from datetime import date
from enum import Enum

from pydantic import BaseModel, ConfigDict


class DocumentType(str, Enum):
    INVOICE = "invoice"
    RECEIPT = "receipt"
    CONTRACT = "contract"
    CORRESPONDENCE = "correspondence"
    OTHER = "other"


class InvoiceFields(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True)

    invoice_number: str | None = None
    supplier: str | None = None
    total_amount: float | None = None
    currency: str | None = None
    due_date: date | None = None
    tax_rate_percent: float | None = None


class ContractFields(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True)

    contract_partner: str | None = None
    contract_number: str | None = None
    start_date: date | None = None
    end_date: date | None = None
    notice_period_text: str | None = None
    contract_amount: float | None = None
    currency: str | None = None


class ExtractedMetadata(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True)

    document_type: DocumentType = DocumentType.OTHER
    title: str | None = None
    issuer_sender: str | None = None
    document_date: date | None = None
    summary: str | None = None
    keywords: list[str] | None = None
    invoice: InvoiceFields | None = None
    contract: ContractFields | None = None


class DocumentMetadata(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True)

    document_id: str
    document_name: str
    document_type: DocumentType = DocumentType.OTHER
    title: str | None = None
    issuer_sender: str | None = None
    document_date: date | None = None
    summary: str | None = None
    keywords: list[str] | None = None
    invoice: InvoiceFields | None = None
    contract: ContractFields | None = None

    @classmethod
    def from_extracted(cls, extracted: ExtractedMetadata, document_id: str, document_name: str) -> "DocumentMetadata":
        return cls(
            document_id=document_id,
            document_name=document_name,
            document_type=extracted.document_type,
            title=extracted.title,
            issuer_sender=extracted.issuer_sender,
            document_date=extracted.document_date,
            summary=extracted.summary,
            keywords=extracted.keywords,
            invoice=extracted.invoice,
            contract=extracted.contract,
        )

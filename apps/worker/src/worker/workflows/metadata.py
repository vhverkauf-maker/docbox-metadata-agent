"""Metadata schema for documents destined for DocBox.

The extraction model fills an ``ExtractedMetadata``; the batch workflow enriches it
with source information into a ``DocumentMetadata``, which is staged as a sidecar
and pushed to DocBox after review. Every field is optional: the model must leave a
field empty rather than invent a value.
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

    source_file_id: str
    source_file_name: str
    document_type: DocumentType = DocumentType.OTHER
    title: str | None = None
    issuer_sender: str | None = None
    document_date: date | None = None
    summary: str | None = None
    keywords: list[str] | None = None
    invoice: InvoiceFields | None = None
    contract: ContractFields | None = None

    @classmethod
    def from_extracted(cls, extracted: ExtractedMetadata, file_id: str, file_name: str) -> "DocumentMetadata":
        return cls(
            source_file_id=file_id,
            source_file_name=file_name,
            document_type=extracted.document_type,
            title=extracted.title,
            issuer_sender=extracted.issuer_sender,
            document_date=extracted.document_date,
            summary=extracted.summary,
            keywords=extracted.keywords,
            invoice=extracted.invoice,
            contract=extracted.contract,
        )


def format_metadata_markdown(meta: DocumentMetadata) -> str:
    """Human-readable review card for the Vibe Work chat."""
    type_labels = {
        DocumentType.INVOICE: "Rechnung",
        DocumentType.RECEIPT: "Beleg",
        DocumentType.CONTRACT: "Vertrag",
        DocumentType.CORRESPONDENCE: "Korrespondenz",
        DocumentType.OTHER: "Sonstiges",
    }

    def line(label: str, value: object) -> str:
        return f"- **{label}:** {value}" if value not in (None, "", []) else ""

    lines = [
        f"### {meta.source_file_name}",
        line("Dokumenttyp", type_labels[meta.document_type]),
        line("Titel", meta.title),
        line("Absender/Aussteller", meta.issuer_sender),
        line("Datum", meta.document_date),
        line("Zusammenfassung", meta.summary),
        line("Schlüsselwörter", ", ".join(meta.keywords) if meta.keywords else None),
    ]
    if meta.invoice:
        lines += [
            line("Rechnungsnummer", meta.invoice.invoice_number),
            line("Lieferant", meta.invoice.supplier),
            line("Betrag", " ".join(str(p) for p in [meta.invoice.total_amount, meta.invoice.currency] if p)),
            line("Fälligkeitsdatum", meta.invoice.due_date),
            line("Steuersatz", f"{meta.invoice.tax_rate_percent} %" if meta.invoice.tax_rate_percent is not None else None),
        ]
    if meta.contract:
        lines += [
            line("Vertragspartner", meta.contract.contract_partner),
            line("Vertragsnummer", meta.contract.contract_number),
            line("Laufzeit", " bis ".join(str(p) for p in [meta.contract.start_date, meta.contract.end_date] if p)),
            line("Kündigungsfrist", meta.contract.notice_period_text),
            line("Betrag", " ".join(str(p) for p in [meta.contract.contract_amount, meta.contract.currency] if p)),
        ]
    return "\n".join(l for l in lines if l)

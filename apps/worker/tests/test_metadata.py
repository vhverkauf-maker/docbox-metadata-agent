"""Schema tests for the DocBox metadata models."""

from datetime import date

from worker.workflows.metadata import (
    DocumentMetadata,
    DocumentType,
    ExtractedMetadata,
    format_metadata_markdown,
)


def test_extracted_defaults_leave_fields_empty() -> None:
    extracted = ExtractedMetadata.model_validate({"document_type": "other"})
    assert extracted.document_type == DocumentType.OTHER
    assert extracted.title is None
    assert extracted.keywords is None
    assert extracted.invoice is None
    assert extracted.contract is None


def test_extracted_parses_invoice_fields() -> None:
    extracted = ExtractedMetadata.model_validate(
        {
            "document_type": "invoice",
            "title": "Rechnung R-2024-0815",
            "issuer_sender": "Muster AG",
            "document_date": "2024-03-01",
            "summary": "Rechnung für Büroausstattung.",
            "keywords": ["Büro", "Ausstattung"],
            "invoice": {
                "invoice_number": "R-2024-0815",
                "supplier": "Muster AG",
                "total_amount": 1234.56,
                "currency": "EUR",
                "due_date": "2024-03-31",
                "tax_rate_percent": 8.1,
            },
        }
    )
    assert extracted.invoice is not None
    assert extracted.invoice.invoice_number == "R-2024-0815"
    assert extracted.invoice.due_date == date(2024, 3, 31)
    assert extracted.document_date == date(2024, 3, 1)


def test_from_extracted_adds_source_information() -> None:
    extracted = ExtractedMetadata.model_validate(
        {
            "document_type": "contract",
            "contract": {"contract_partner": "Muster GmbH", "contract_number": "V-42"},
        }
    )
    meta = DocumentMetadata.from_extracted(extracted, "12345", "vertrag.pdf")
    assert meta.source_file_id == "12345"
    assert meta.source_file_name == "vertrag.pdf"
    assert meta.document_type == DocumentType.CONTRACT
    assert meta.contract is not None
    assert meta.contract.contract_partner == "Muster GmbH"


def test_format_metadata_markdown_renders_review_card() -> None:
    extracted = ExtractedMetadata.model_validate(
        {
            "document_type": "invoice",
            "title": "Rechnung",
            "invoice": {"invoice_number": "R-1", "total_amount": 99.5, "currency": "EUR"},
        }
    )
    meta = DocumentMetadata.from_extracted(extracted, "1", "rechnung.pdf")
    markdown = format_metadata_markdown(meta)
    assert "rechnung.pdf" in markdown
    assert "Rechnung" in markdown
    assert "R-1" in markdown
    assert "99.5 EUR" in markdown


def test_format_metadata_markdown_omits_empty_fields() -> None:
    meta = DocumentMetadata(source_file_id="1", source_file_name="leer.pdf")
    markdown = format_metadata_markdown(meta)
    assert "Titel" not in markdown
    assert "Lieferant" not in markdown
    assert "Vertragspartner" not in markdown

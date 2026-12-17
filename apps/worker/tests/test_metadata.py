"""Schema tests for the DOCBOX metadata models."""

from datetime import date

from worker.workflows.metadata import (
    DocumentMetadata,
    DocumentType,
    ExtractedMetadata,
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


def test_from_extracted_adds_document_information() -> None:
    extracted = ExtractedMetadata.model_validate(
        {
            "document_type": "contract",
            "contract": {"contract_partner": "Muster GmbH", "contract_number": "V-42"},
        }
    )
    meta = DocumentMetadata.from_extracted(extracted, "1036", "vertrag.pdf")
    assert meta.document_id == "1036"
    assert meta.document_name == "vertrag.pdf"
    assert meta.document_type == DocumentType.CONTRACT
    assert meta.contract is not None
    assert meta.contract.contract_partner == "Muster GmbH"

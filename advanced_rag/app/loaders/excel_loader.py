"""
Excel Loader — extracts data from .xlsx/.xls files using openpyxl.
Each sheet becomes a separate LoadedPage.
Also handles CSV files via DuckDB for efficient querying.
"""

from pathlib import Path
from typing import Optional

from loguru import logger

from app.loaders.base_loader import BaseLoader, LoadedPage, LoaderResult
from app.core.exceptions import IngestionError
from app.utils.text_utils import clean_text


class ExcelLoader(BaseLoader):
    """Extract text from Excel files (each sheet → one page)."""

    supported_mime_types = [
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "application/vnd.ms-excel",
    ]

    async def load(self, file_path: Path) -> LoaderResult:
        """Load all sheets from an Excel workbook."""
        try:
            import openpyxl
            wb = openpyxl.load_workbook(str(file_path), read_only=True, data_only=True)
        except Exception as e:
            raise IngestionError(
                message=f"Failed to open Excel file: {file_path.name}",
                detail=str(e),
            )

        pages: list[LoadedPage] = []

        for sheet_idx, sheet_name in enumerate(wb.sheetnames):
            try:
                ws = wb[sheet_name]
                text = self._sheet_to_text(ws, sheet_name)
                cleaned = clean_text(text)

                if cleaned.strip():
                    pages.append(LoadedPage(
                        content=cleaned,
                        page_number=sheet_idx + 1,
                        metadata={
                            "source": file_path.name,
                            "sheet_name": sheet_name,
                            "sheet_index": sheet_idx + 1,
                            "total_sheets": len(wb.sheetnames),
                            "max_row": ws.max_row,
                            "max_col": ws.max_column,
                        },
                    ))
            except Exception as e:
                logger.warning(f"Failed to process sheet '{sheet_name}': {e}")
                continue

        wb.close()

        logger.info(
            f"Excel loaded: {file_path.name}",
            sheets=len(wb.sheetnames),
            pages_with_content=len(pages),
        )

        return LoaderResult(
            pages=pages,
            total_pages=len(wb.sheetnames),
            document_metadata={
                "sheet_names": wb.sheetnames,
                "total_sheets": len(wb.sheetnames),
            },
        )

    def _sheet_to_text(self, ws, sheet_name: str) -> str:
        """Convert a worksheet to readable text (header row + data rows)."""
        rows_text = [f"[Sheet: {sheet_name}]"]
        header_row: Optional[list[str]] = None

        for row_idx, row in enumerate(ws.iter_rows(values_only=True)):
            cells = [str(cell) if cell is not None else "" for cell in row]

            # Skip completely empty rows
            if not any(c.strip() for c in cells):
                continue

            if row_idx == 0:
                header_row = cells
                rows_text.append(" | ".join(cells))
                rows_text.append("-" * 60)
            else:
                # If we have headers, format as "Header: Value" for better RAG
                if header_row and len(cells) == len(header_row):
                    pairs = []
                    for h, v in zip(header_row, cells):
                        if v.strip():
                            pairs.append(f"{h}: {v}")
                    if pairs:
                        rows_text.append("; ".join(pairs))
                else:
                    rows_text.append(" | ".join(cells))

        return "\n".join(rows_text)


class CSVLoader(BaseLoader):
    """Load CSV files using DuckDB for efficient parsing."""

    supported_mime_types = ["text/csv"]

    async def load(self, file_path: Path) -> LoaderResult:
        """Load and convert a CSV file to text using DuckDB."""
        try:
            import duckdb
            conn = duckdb.connect(":memory:")
            df = conn.execute(
                f"SELECT * FROM read_csv_auto('{str(file_path)}')"
            ).fetchdf()
            conn.close()
        except Exception as e:
            # Fallback: plain text reading
            logger.warning(f"DuckDB CSV parse failed, falling back to text: {e}")
            return await self._fallback_load(file_path)

        # Convert DataFrame to readable text
        headers = list(df.columns)
        rows_text = [f"[CSV: {file_path.name}]"]
        rows_text.append(" | ".join(headers))
        rows_text.append("-" * 60)

        for _, row in df.iterrows():
            pairs = []
            for h in headers:
                val = str(row[h]) if row[h] is not None else ""
                if val.strip() and val != "nan":
                    pairs.append(f"{h}: {val}")
            if pairs:
                rows_text.append("; ".join(pairs))

        content = clean_text("\n".join(rows_text))

        pages = [LoadedPage(
            content=content,
            page_number=1,
            metadata={
                "source": file_path.name,
                "rows": len(df),
                "columns": len(headers),
                "column_names": headers,
            },
        )]

        logger.info(
            f"CSV loaded via DuckDB: {file_path.name}",
            rows=len(df),
            columns=len(headers),
        )

        return LoaderResult(
            pages=pages,
            document_metadata={
                "rows": len(df),
                "columns": len(headers),
                "column_names": headers,
            },
        )

    async def _fallback_load(self, file_path: Path) -> LoaderResult:
        """Fallback: read CSV as plain text if DuckDB fails."""
        text = file_path.read_text(encoding="utf-8", errors="replace")
        cleaned = clean_text(text)
        return LoaderResult(
            pages=[LoadedPage(content=cleaned, page_number=1, metadata={"source": file_path.name})],
        )

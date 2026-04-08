"""
Loader Factory — routes documents to the correct loader by MIME type.
Uses content-based MIME detection (not file extensions) to prevent silent corruption.

Usage:
    loader = LoaderFactory.get_loader(mime_type)
    result = await loader.load(file_path)
"""

from app.loaders.base_loader import BaseLoader
from app.loaders.pdf_loader import PDFLoader
from app.loaders.docx_loader import DocxLoader
from app.loaders.excel_loader import ExcelLoader, CSVLoader
from app.loaders.txt_loader import TxtLoader
from app.loaders.image_loader import ImageLoader
from app.core.exceptions import UnsupportedFileTypeError


class LoaderFactory:
    """
    Factory that maps MIME types to loader instances.
    Loaders are instantiated once and reused (stateless).
    """

    _loaders: list[BaseLoader] = [
        PDFLoader(),
        DocxLoader(),
        ExcelLoader(),
        CSVLoader(),
        TxtLoader(),
        ImageLoader(),
    ]

    _mime_map: dict[str, BaseLoader] = {}

    @classmethod
    def _build_map(cls) -> None:
        """Build MIME → loader mapping (lazy, once)."""
        if cls._mime_map:
            return
        for loader in cls._loaders:
            for mime in loader.supported_mime_types:
                cls._mime_map[mime] = loader

    @classmethod
    def get_loader(cls, mime_type: str) -> BaseLoader:
        """
        Get the appropriate loader for a MIME type.
        
        Args:
            mime_type: Detected MIME type of the uploaded file.
            
        Returns:
            BaseLoader instance that can handle this type.
            
        Raises:
            UnsupportedFileTypeError: If no loader exists for this MIME type.
        """
        cls._build_map()
        loader = cls._mime_map.get(mime_type)
        if not loader:
            raise UnsupportedFileTypeError(mime_type)
        return loader

    @classmethod
    def supported_types(cls) -> list[str]:
        """Return all MIME types this factory can handle."""
        cls._build_map()
        return list(cls._mime_map.keys())

    @classmethod
    def get_loader_name(cls, mime_type: str) -> str:
        """Get the class name of the loader for a MIME type."""
        loader = cls.get_loader(mime_type)
        return loader.__class__.__name__

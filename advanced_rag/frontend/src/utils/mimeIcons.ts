import PictureAsPdfIcon from '@mui/icons-material/PictureAsPdf';
import DescriptionIcon from '@mui/icons-material/Description';
import TableChartIcon from '@mui/icons-material/TableChart';
import TextSnippetIcon from '@mui/icons-material/TextSnippet';
import ImageIcon from '@mui/icons-material/Image';
import InsertDriveFileIcon from '@mui/icons-material/InsertDriveFile';
import type { SvgIcon } from '@mui/material';

type IconComponent = typeof SvgIcon;

interface MimeInfo {
  icon: IconComponent;
  color: string;
  label: string;
}

const mimeMap: Record<string, MimeInfo> = {
  'application/pdf': { icon: PictureAsPdfIcon, color: '#EF4444', label: 'PDF' },
  'application/vnd.openxmlformats-officedocument.wordprocessingml.document': {
    icon: DescriptionIcon, color: '#3B82F6', label: 'DOCX',
  },
  'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet': {
    icon: TableChartIcon, color: '#10B981', label: 'XLSX',
  },
  'application/vnd.ms-excel': { icon: TableChartIcon, color: '#10B981', label: 'XLS' },
  'text/csv': { icon: TableChartIcon, color: '#F59E0B', label: 'CSV' },
  'text/plain': { icon: TextSnippetIcon, color: '#94A3B8', label: 'TXT' },
  'text/markdown': { icon: TextSnippetIcon, color: '#94A3B8', label: 'MD' },
  'image/png': { icon: ImageIcon, color: '#A78BFA', label: 'PNG' },
  'image/jpeg': { icon: ImageIcon, color: '#A78BFA', label: 'JPG' },
  'image/tiff': { icon: ImageIcon, color: '#A78BFA', label: 'TIFF' },
};

const defaultInfo: MimeInfo = {
  icon: InsertDriveFileIcon, color: '#64748B', label: 'File',
};

export function getMimeInfo(mime: string): MimeInfo {
  return mimeMap[mime] || defaultInfo;
}

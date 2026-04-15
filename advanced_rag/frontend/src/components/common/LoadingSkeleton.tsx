import { Skeleton, Box, type SxProps } from '@mui/material';

interface Props {
  rows?: number;
  height?: number;
  sx?: SxProps;
}

export default function LoadingSkeleton({ rows = 4, height = 56, sx }: Props) {
  return (
    <Box sx={{ display: 'flex', flexDirection: 'column', gap: 1.5, ...sx }}>
      {Array.from({ length: rows }).map((_, i) => (
        <Skeleton
          key={i}
          variant="rounded"
          height={height}
          sx={{
            bgcolor: 'rgba(255,255,255,0.04)',
            borderRadius: 2,
          }}
        />
      ))}
    </Box>
  );
}

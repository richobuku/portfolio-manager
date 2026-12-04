import React from 'react';
import { Chip, Tooltip, Box, Typography } from '@mui/material';
import { CheckCircle, WarningAmber, ErrorOutline } from '@mui/icons-material';

const STATUS_META = {
  COMPLETE: {
    label: 'Complete',
    bg: '#E8F5E9',
    color: '#2E7D32',
    border: '#A5D6A7',
    Icon: CheckCircle,
  },
  COMPLETE_WITH_WARNINGS: {
    label: 'Warnings',
    bg: '#FFF8E1',
    color: '#E65100',
    border: '#FFE082',
    Icon: WarningAmber,
  },
  INCOMPLETE: {
    label: 'Incomplete',
    bg: '#FFEBEE',
    color: '#C62828',
    border: '#EF9A9A',
    Icon: ErrorOutline,
  },
};

export default function CompletenessBadge({ check, size = 'small' }) {
  if (!check || !check.status) return null;
  const meta = STATUS_META[check.status] || STATUS_META.INCOMPLETE;
  const { Icon } = meta;
  const issues = (check.items || []).filter((it) => it.status === 'missing' || it.status === 'warning');

  const tooltipContent = (
    <Box sx={{ p: 0.5, maxWidth: 320 }}>
      <Typography variant="caption" fontWeight={700} sx={{ display: 'block', mb: 0.5 }}>
        Completeness: {meta.label}
      </Typography>
      {issues.length === 0 ? (
        <Typography variant="caption" sx={{ display: 'block' }}>
          All completeness checks passed.
        </Typography>
      ) : (
        issues.map((it, idx) => (
          <Typography key={idx} variant="caption" sx={{ display: 'block', mb: 0.25 }}>
            • <strong>{it.status === 'missing' ? 'Missing' : 'Warning'}:</strong> {it.message}
          </Typography>
        ))
      )}
    </Box>
  );

  const chipLabel =
    check.status === 'INCOMPLETE' && check.missing_count
      ? `Incomplete (${check.missing_count})`
      : check.status === 'COMPLETE_WITH_WARNINGS' && check.warning_count
        ? `Warnings (${check.warning_count})`
        : meta.label;

  return (
    <Tooltip title={tooltipContent} arrow placement="top">
      <Chip
        size={size}
        icon={<Icon sx={{ fontSize: '14px !important', color: `${meta.color} !important` }} />}
        label={chipLabel}
        sx={{
          bgcolor: meta.bg,
          color: meta.color,
          border: `1px solid ${meta.border}`,
          fontWeight: 600,
          fontSize: 11,
          height: 22,
          ml: 0.5,
        }}
      />
    </Tooltip>
  );
}

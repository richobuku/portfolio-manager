import React, { useState, useEffect, useCallback } from 'react';
import {
  Badge, IconButton, Popover, Box, Typography, Button,
  Divider, List, ListItem, ListItemText, Chip, CircularProgress,
} from '@mui/material';
import { Notifications as NotificationsIcon, DoneAll } from '@mui/icons-material';
import { API_ENDPOINTS } from '../config';

const STATUS_STYLE = {
  COMPLETE: { bg: '#E8F5E9', color: '#2E7D32', label: 'Complete' },
  COMPLETE_WITH_WARNINGS: { bg: '#FFF8E1', color: '#E65100', label: 'Warnings' },
  INCOMPLETE: { bg: '#FFEBEE', color: '#C62828', label: 'Action Needed' },
};

export default function AdminNotificationBell({ token, iconColor = 'inherit' }) {
  const [anchorEl, setAnchorEl] = useState(null);
  const [unreadCount, setUnreadCount] = useState(0);
  const [notifications, setNotifications] = useState([]);
  const [loading, setLoading] = useState(false);

  const fetchNotifications = useCallback(async () => {
    if (!token) return;
    try {
      const res = await fetch(API_ENDPOINTS.NOTIFICATIONS, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) return;
      const data = await res.json();
      setUnreadCount(data.unread_count || 0);
      setNotifications(data.notifications || []);
    } catch (_) {
      // Non-fatal background poll
    }
  }, [token]);

  useEffect(() => {
    fetchNotifications();
    const timer = setInterval(fetchNotifications, 60000);
    return () => clearInterval(timer);
  }, [fetchNotifications]);

  const handleOpen = (e) => {
    setAnchorEl(e.currentTarget);
    fetchNotifications();
  };

  const handleClose = () => setAnchorEl(null);

  const markRead = async (id = null) => {
    if (!token) return;
    setLoading(true);
    try {
      const res = await fetch(API_ENDPOINTS.NOTIFICATIONS_MARK_READ, {
        method: 'POST',
        headers: {
          Authorization: `Bearer ${token}`,
          'Content-Type': 'application/json',
        },
        body: JSON.stringify(id ? { id } : {}),
      });
      if (res.ok) {
        const data = await res.json();
        setUnreadCount(data.unread_count || 0);
        setNotifications((prev) =>
          prev.map((n) => (id === null || n.id === id ? { ...n, is_read: true } : n))
        );
      }
    } catch (_) {
      // Ignore
    } finally {
      setLoading(false);
    }
  };

  const open = Boolean(anchorEl);

  return (
    <>
      <IconButton
        color="inherit"
        onClick={handleOpen}
        aria-label="Submission notifications"
        data-testid="admin-notification-bell"
        sx={{ color: iconColor }}
      >
        <Badge badgeContent={unreadCount} color="error" max={99}>
          <NotificationsIcon />
        </Badge>
      </IconButton>
      <Popover
        open={open}
        anchorEl={anchorEl}
        onClose={handleClose}
        anchorOrigin={{ vertical: 'bottom', horizontal: 'right' }}
        transformOrigin={{ vertical: 'top', horizontal: 'right' }}
        PaperProps={{ sx: { width: 380, maxWidth: '92vw', maxHeight: 480 } }}
      >
        <Box sx={{ px: 2, py: 1.25, display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
          <Typography variant="subtitle2" fontWeight={700}>
            BGE Submissions ({unreadCount} unread)
          </Typography>
          {unreadCount > 0 && (
            <Button
              size="small"
              startIcon={loading ? <CircularProgress size={12} /> : <DoneAll fontSize="small" />}
              onClick={() => markRead(null)}
              disabled={loading}
              sx={{ textTransform: 'none', fontSize: 12 }}
            >
              Mark all read
            </Button>
          )}
        </Box>
        <Divider />
        {notifications.length === 0 ? (
          <Box sx={{ p: 3, textAlign: 'center' }}>
            <Typography variant="body2" color="text.secondary">
              No recent submission notifications.
            </Typography>
          </Box>
        ) : (
          <List dense sx={{ p: 0, maxHeight: 390, overflowY: 'auto' }}>
            {notifications.map((n) => {
              const st = STATUS_STYLE[n.status] || STATUS_STYLE.COMPLETE;
              return (
                <ListItem
                  key={n.id}
                  alignItems="flex-start"
                  onClick={() => { if (!n.is_read) markRead(n.id); }}
                  sx={{
                    cursor: 'pointer',
                    bgcolor: n.is_read ? 'transparent' : 'rgba(25, 118, 210, 0.06)',
                    borderBottom: '1px solid #f0f0f0',
                    '&:hover': { bgcolor: 'rgba(0,0,0,0.03)' },
                  }}
                >
                  <ListItemText
                    primary={
                      <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75, flexWrap: 'wrap' }}>
                        <Chip
                          size="small"
                          label={st.label}
                          sx={{ bgcolor: st.bg, color: st.color, fontWeight: 700, fontSize: 10, height: 18 }}
                        />
                        <Typography variant="body2" fontWeight={n.is_read ? 500 : 700} sx={{ fontSize: 12.5 }}>
                          {n.title}
                        </Typography>
                      </Box>
                    }
                    secondary={
                      <Box sx={{ mt: 0.4 }}>
                        <Typography variant="caption" color="text.secondary" sx={{ display: 'block' }}>
                          {n.message}
                        </Typography>
                        {n.created_at && (
                          <Typography variant="caption" color="text.disabled" sx={{ fontSize: 10 }}>
                            {new Date(n.created_at).toLocaleString()}
                          </Typography>
                        )}
                      </Box>
                    }
                  />
                </ListItem>
              );
            })}
          </List>
        )}
      </Popover>
    </>
  );
}

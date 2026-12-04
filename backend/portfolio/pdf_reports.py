"""PDF generation for MSME visit reports and BGE group reports.

Uses ReportLab Platypus (paragraphs/tables flowing onto pages) so the
output paginates cleanly without us hand-cranking coordinates.

Branded palette: navy #1A2F4B header, GIZ red #C8102E accents,
GIZ logo (German Cooperation + Implemented by giz) and GOPA Pro logo
embedded in the header band on every page.
"""
import io
import os
import logging
import subprocess
import tempfile
from xml.sax.saxutils import escape as xml_escape
from PIL import Image as PILImage
import reportlab.rl_config
from reportlab.lib import colors
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle,
    HRFlowable, KeepTogether, Image as RLImage,
)
from reportlab.lib.enums import TA_LEFT, TA_JUSTIFY, TA_CENTER

logger = logging.getLogger(__name__)

NAVY = HexColor('#1A2F4B')
RED  = HexColor('#C8102E')
GREY = HexColor('#666666')
LIGHT_GREY = HexColor('#F5F5F5')

SIG_H = 10 * mm  # signature block height — 50% of original 20mm

# Fonts: Use DejaVu Sans TrueType embedded fonts across all documents
_FONT_DIR = os.path.join(os.path.dirname(__file__), 'static', 'portfolio', 'fonts')
FONT_REGULAR     = 'DejaVuSans'
FONT_BOLD        = 'DejaVuSans-Bold'
FONT_ITALIC      = 'DejaVuSans-Oblique'
FONT_BOLD_ITALIC = 'DejaVuSans-BoldOblique'


def _init_fonts():
    """Register embedded TrueType fonts (DejaVu Sans) and family mappings.
    Ensures zero Type 1 or non-embedded standard-14 fonts are left in the file."""
    if getattr(_init_fonts, '_done', False):
        return

    reg_path = os.path.join(_FONT_DIR, 'DejaVuSans.ttf')
    bold_path = os.path.join(_FONT_DIR, 'DejaVuSans-Bold.ttf')
    italic_path = os.path.join(_FONT_DIR, 'DejaVuSans-Oblique.ttf')
    bi_path = os.path.join(_FONT_DIR, 'DejaVuSans-BoldOblique.ttf')

    for name, p in [
        (FONT_REGULAR, reg_path),
        (FONT_BOLD, bold_path),
        (FONT_ITALIC, italic_path),
        (FONT_BOLD_ITALIC, bi_path),
        # Alias Helvetica to DejaVuSans TTF so any external or default lookup is embedded
        ('Helvetica', reg_path),
        ('Helvetica-Bold', bold_path),
        ('Helvetica-Oblique', italic_path),
        ('Helvetica-BoldOblique', bi_path),
    ]:
        if os.path.isfile(p):
            pdfmetrics.registerFont(TTFont(name, p))

    # Register font families so <b> and <i> tags resolve automatically
    for fam in ['DejaVuSans', 'Helvetica']:
        pdfmetrics.registerFontFamily(
            fam,
            normal=FONT_REGULAR,
            bold=FONT_BOLD,
            italic=FONT_ITALIC,
            boldItalic=FONT_BOLD_ITALIC,
        )

    # Set canvas default font to the embedded font
    reportlab.rl_config.canvas_basefontname = FONT_REGULAR
    # Set bulletFontName default on ParagraphStyle class to avoid ZapfDingbats/Helvetica
    ParagraphStyle.bulletFontName = FONT_REGULAR

    _init_fonts._done = True


_init_fonts()


# Logo assets — copied into static/portfolio/images/ alongside the React
# /public copies, so the PDF generator doesn't depend on the frontend
# build artefacts.
_LOGO_DIR = os.path.join(os.path.dirname(__file__), 'static', 'portfolio', 'images')
GIZ_LOGO_PATH  = os.path.join(_LOGO_DIR, 'giz-logo.png')
GOPA_LOGO_PATH = os.path.join(_LOGO_DIR, 'gopa-logo.png')

_FLATTENED_IMAGE_CACHE = {}


def _flatten_image(source):
    """
    Flattens any alpha channel onto a solid white (255, 255, 255) background.
    source can be a filepath, bytes, BytesIO, or PIL Image.
    Returns an ImageReader with a pure RGB JPEG (no transparency, no smask).
    Static filesystem paths (e.g. GIZ/GOPA/EU logos) are cached; raw bytes
    and BytesIO streams are NOT cached to prevent unbounded RSS growth.
    """
    if source is None:
        return None
    cache_key = source if isinstance(source, str) else None
    if cache_key is not None and cache_key in _FLATTENED_IMAGE_CACHE:
        return _FLATTENED_IMAGE_CACHE[cache_key]

    try:
        if isinstance(source, str):
            if not os.path.isfile(source):
                _FLATTENED_IMAGE_CACHE[cache_key] = None
                return None
            pil_img = PILImage.open(source)
        elif isinstance(source, bytes):
            pil_img = PILImage.open(io.BytesIO(source))
        elif hasattr(source, 'read'):
            source.seek(0)
            pil_img = PILImage.open(source)
        else:
            pil_img = source

        # If image has alpha channel or palette transparency, composite over pure white
        if pil_img.mode in ('RGBA', 'LA') or (pil_img.mode == 'P' and 'transparency' in pil_img.info):
            rgba = pil_img.convert('RGBA')
            bg = PILImage.new('RGB', rgba.size, (255, 255, 255))
            alpha = rgba.split()[3]
            bg.paste(rgba, mask=alpha)
            rgb_img = bg
        else:
            rgb_img = pil_img.convert('RGB')

        buf = io.BytesIO()
        rgb_img.save(buf, format='JPEG', quality=95)
        buf.seek(0)
        reader = ImageReader(buf)
        if cache_key is not None:
            _FLATTENED_IMAGE_CACHE[cache_key] = reader
        return reader
    except Exception as exc:
        logger.warning("Failed to flatten image: %s", exc)
        if cache_key is not None:
            _FLATTENED_IMAGE_CACHE[cache_key] = None
        return None


def _safe_image(path):
    """Return flattened ImageReader if file exists, else None."""
    return _flatten_image(path)


def _styles():
    _init_fonts()
    base = getSampleStyleSheet()
    for s_obj in base.byName.values():
        s_obj.fontName = FONT_REGULAR
        s_obj.bulletFontName = FONT_REGULAR
    s = {
        'h1':    ParagraphStyle('h1',    parent=base['Heading1'], fontSize=18, textColor=NAVY, spaceAfter=4, fontName=FONT_BOLD, bulletFontName=FONT_REGULAR),
        'sub':   ParagraphStyle('sub',   parent=base['Normal'],   fontSize=10, textColor=GREY, spaceAfter=10, fontName=FONT_REGULAR, bulletFontName=FONT_REGULAR),
        'h2':    ParagraphStyle('h2',    parent=base['Heading2'], fontSize=12, textColor=NAVY, spaceBefore=12, spaceAfter=4, fontName=FONT_BOLD, bulletFontName=FONT_REGULAR),
        'label': ParagraphStyle('lbl',   parent=base['Normal'],   fontSize=8,  textColor=GREY, spaceAfter=2, fontName=FONT_REGULAR, bulletFontName=FONT_REGULAR),
        'body':  ParagraphStyle('body',  parent=base['Normal'],   fontSize=10, leading=14, alignment=TA_JUSTIFY, spaceAfter=8, fontName=FONT_REGULAR, bulletFontName=FONT_REGULAR),
        'meta':  ParagraphStyle('meta',  parent=base['Normal'],   fontSize=9,  textColor=GREY, fontName=FONT_REGULAR, bulletFontName=FONT_REGULAR),
        'sectiontitle': ParagraphStyle('sectiontitle', parent=base['Normal'], fontSize=11, textColor=RED, spaceBefore=12, spaceAfter=2, fontName=FONT_BOLD, bulletFontName=FONT_REGULAR),
    }
    return s


def _header(canvas, doc):
    """Painted on every page — white band with GOPA logo (left), PRUDEV II
    wordmark (centre), GIZ logo (right). A 1.5 mm GIZ-red rule sits below
    the band as the visual brand accent."""
    canvas.saveState()
    w, h = A4
    band_height = 24 * mm

    # Background band: white surface so the logo backgrounds look clean.
    canvas.setFillColorRGB(1, 1, 1)
    canvas.rect(0, h - band_height, w, band_height, fill=1, stroke=0)

    # GIZ-red accent rule sitting flush below the white band
    canvas.setFillColor(RED)
    canvas.rect(0, h - band_height - 1.5 * mm, w, 1.5 * mm, fill=1, stroke=0)

    # ── Left: GOPA Pro logo (flattened RGB JPEG, no mask) ────────────────
    gopa = _safe_image(GOPA_LOGO_PATH)
    if gopa:
        # GOPA Pro aspect ratio ≈ 5.30:1; render at 10.5mm tall.
        logo_h = 10.5 * mm
        logo_w = logo_h * 5.30
        canvas.drawImage(
            gopa,
            x=14 * mm, y=h - band_height + (band_height - logo_h) / 2,
            width=logo_w, height=logo_h,
            preserveAspectRatio=True,
        )

    # ── Right: GIZ + German Cooperation lockup (flattened RGB JPEG, no mask)
    giz = _safe_image(GIZ_LOGO_PATH)
    if giz:
        # GIZ aspect ratio ≈ 2.71:1 (German Cooperation + "Implemented by giz")
        logo_h = 16 * mm
        logo_w = logo_h * 2.71
        canvas.drawImage(
            giz,
            x=w - 14 * mm - logo_w, y=h - band_height + (band_height - logo_h) / 2,
            width=logo_w, height=logo_h,
            preserveAspectRatio=True,
        )

    # ── Centre: programme wordmark ───────────────────────────────────────
    centre_y = h - band_height / 2
    canvas.setFillColor(NAVY)
    canvas.setFont(FONT_BOLD, 13)
    canvas.drawCentredString(w / 2, centre_y + 2 * mm, 'PRUDEV II')
    canvas.setFillColor(GREY)
    canvas.setFont(FONT_REGULAR, 8)
    canvas.drawCentredString(w / 2, centre_y - 2 * mm, 'Portfolio Manager · MSME Programme')

    # ── Footer ───────────────────────────────────────────────────────────
    canvas.setFillColor(GREY)
    canvas.setFont(FONT_REGULAR, 8)
    canvas.drawCentredString(
        w / 2, 10 * mm,
        f'Page {doc.page} · PRUDEV II Programme · GIZ · GOPA Pro'
    )
    canvas.restoreState()


def _kv_table(rows):
    """Two-column key/value table used for the metadata strip."""
    t = Table(rows, colWidths=[40 * mm, 130 * mm], hAlign='LEFT')
    t.setStyle(TableStyle([
        ('FONT',       (0, 0), (0, -1), FONT_BOLD,    9),
        ('FONT',       (1, 0), (1, -1), FONT_REGULAR, 10),
        ('TEXTCOLOR',  (0, 0), (0, -1), GREY),
        ('TEXTCOLOR',  (1, 0), (1, -1), NAVY),
        ('VALIGN',     (0, 0), (-1, -1), 'TOP'),
        ('LINEBELOW',  (0, 0), (-1, -1), 0.25, LIGHT_GREY),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
        ('TOPPADDING',    (0, 0), (-1, -1), 6),
    ]))
    return t


def _safe_html(text):
    """Escape user-entered text for ReportLab Paragraph (which parses XML/HTML
    markup) and convert newlines to <br/>. Without this, an `&`, `<`, or `>`
    in any narrative field crashes the build with a parse error or — worse —
    is interpreted as markup."""
    if text is None:
        return ''
    return xml_escape(str(text)).replace('\n', '<br/>')


def _section(s, title, body_text):
    """A titled paragraph block. body_text is whatever's stored, may be empty."""
    body = (body_text or '').strip() or '—'
    return [
        Paragraph(_safe_html(title), s['sectiontitle']),
        Paragraph(_safe_html(body), s['body']),
    ]


def _build_doc():
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=A4,
        leftMargin=20 * mm, rightMargin=20 * mm,
        # Header band is 24mm + 1.5mm accent + 8mm visual breathing room
        topMargin=34 * mm, bottomMargin=18 * mm,
    )
    return buf, doc


def _sig_block(s, bge, signed_date=None, reviewer_label='Reviewed by (Senior BGE / Admin)',
               sig_label='BGE Signature', reviewer_name=None, reviewer_position=None):
    """Signature row appended to the bottom of any BGE-authored document.
    Left column: endorser/reviewer block (name+position pre-printed if supplied).
    Right column: BGE signature image if available, otherwise blank of same height.
    """
    from reportlab.platypus import Image as RLImage, KeepTogether

    reviewer_col = [
        Paragraph(reviewer_label, s['label']),
        Spacer(1, 4),
        Spacer(1, SIG_H),           # signature placeholder
        Paragraph('_' * 35, s['body']),
        Paragraph(f'Name: {reviewer_name}' if reviewer_name else 'Name: ___________________________', s['meta']),
        Paragraph(f'Position: {reviewer_position}' if reviewer_position else 'Position: ________________________', s['meta']),
        Paragraph('Date: ____________________________', s['meta']),
    ]

    bge_col = [Paragraph(sig_label, s['label']), Spacer(1, 4)]
    sig_drawn = False
    if bge and getattr(bge, 'signature_data', None):
        try:
            flat_reader = _flatten_image(bytes(bge.signature_data))
            if flat_reader:
                bge_col.append(RLImage(flat_reader, width=40 * mm, height=SIG_H, kind='proportional'))
                sig_drawn = True
        except Exception:
            pass
    if not sig_drawn and bge and bge.signature:
        try:
            sig_path = bge.signature.path
            if os.path.isfile(sig_path):
                flat_reader = _flatten_image(sig_path)
                if flat_reader:
                    bge_col.append(RLImage(flat_reader, width=40 * mm, height=SIG_H, kind='proportional'))
                    sig_drawn = True
        except Exception:
            pass
    if not sig_drawn:
        bge_col.append(Spacer(1, SIG_H))

    # Format date — signed_date may be a date, datetime, or string
    if signed_date:
        try:
            date_str = signed_date.strftime('%d %b %Y') if hasattr(signed_date, 'strftime') else str(signed_date)[:10]
        except Exception:
            date_str = str(signed_date)
    else:
        date_str = None

    bge_col += [
        Paragraph('_' * 35, s['body']),
        Paragraph(_safe_html(bge.name if bge else '—'), s['body']),
        Paragraph(_safe_html((bge.bge_code if bge else '') or ''), s['label']),
        Paragraph(
            f'Date: {date_str}' if date_str else 'Date: ___________________________',
            s['meta'],
        ),
    ]

    t = Table([[reviewer_col, bge_col]], colWidths=[85 * mm, 85 * mm], hAlign='LEFT')
    t.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP')]))
    return KeepTogether([t])


def render_msme_report(report):
    """Build a styled PDF for one MSMEReport."""
    from django.conf import settings as django_settings

    s = _styles()
    buf, doc = _build_doc()
    story = []

    msme = report.msme
    bge  = report.bge
    is_annual = getattr(report, 'visit_type', '') == 'annual_review'
    is_bcp    = getattr(report, 'visit_type', '') == 'bcp_facilitation'

    # Retrieve matching work order early so it can be cited in metadata and signature blocks
    endorser_name = endorser_position = None
    wo = None
    try:
        from .models import WorkOrder
        wo = WorkOrder.objects.filter(
            bge=bge,
            start_date__isnull=False,
            end_date__isnull=False,
            start_date__lte=report.visit_date,
            end_date__gte=report.visit_date,
        ).select_related('created_by').first()
        if not wo and bge:
            wo = WorkOrder.objects.filter(
                bge=bge,
                work_order_type__in=['fi_mobilisation_bcp', 'agro_biz_continuity', 'bcp_tool_training']
            ).order_by('-issue_date').first()
        if wo and wo.created_by:
            endorser_name = (wo.created_by.get_full_name().strip()
                             or wo.created_by.username)
            endorser_position = wo.team_leader_position or 'Team Leader, PRUDEV II — GOPA Pro'
        elif wo:
            endorser_name     = wo.team_leader_name or None
            endorser_position = wo.team_leader_position or None
    except Exception:
        pass

    if not endorser_name:
        endorser_name     = getattr(django_settings, 'REPORT_ENDORSER_NAME',     None)
        endorser_position = getattr(django_settings, 'REPORT_ENDORSER_POSITION', None)

    visit_label = report.get_visit_type_display() if hasattr(report, 'get_visit_type_display') else report.visit_type

    if is_bcp:
        story.append(Paragraph(_safe_html(f'BGE Facilitation & Accountability Report — {msme.business_name}'), s['h1']))
        story.append(Paragraph(f'Business Continuity Planning (BCP) Field Implementation · {report.visit_date}', s['sub']))
        gps_txt = 'Verified on-site at premises'
        if getattr(report, 'visit_latitude', None) and getattr(report, 'visit_longitude', None):
            gps_txt = f"{report.visit_latitude:.4f}, {report.visit_longitude:.4f}"
            if getattr(report, 'visit_gps_accuracy', None):
                gps_txt += f" (±{int(report.visit_gps_accuracy)}m)"

        story.append(_kv_table([
            ['Target MSME',       msme.business_name],
            ['MSME Code',         msme.msme_code or '—'],
            ['Owner / Contact',   f"{msme.owner_name or '—'} ({msme.phone or '—'})"],
            ['Sector / Location', f"{msme.sector or '—'} · {msme.city or msme.state or '—'}"],
            ['Lead BGE',          f"{bge.name if bge else '—'} ({(bge.bge_code if bge else '') or '—'})"],
            ['BGE Contact',       f"{bge.phone or '—'} | {bge.email or '—'}" if bge else '—'],
            ['Work Order Ref',    (wo.work_order_number if wo else '') or 'BCP Field Implementation'],
            ['Field Location',    gps_txt],
            ['Report Status',     report.get_status_display() if hasattr(report, 'get_status_display') else report.status],
        ]))
    else:
        story.append(Paragraph(_safe_html(f'Visit Report — {msme.business_name}'), s['h1']))
        story.append(Paragraph(f'{visit_label} · {report.visit_date}', s['sub']))

        story.append(_kv_table([
            ['MSME',          msme.business_name],
            ['MSME Code',     msme.msme_code or '—'],
            ['Owner',         msme.owner_name or '—'],
            ['Location',      f'{msme.city or "—"}, {msme.state or "—"}'],
            ['BGE',           bge.name if bge else '—'],
            ['BGE Code',      (bge.bge_code if bge else '') or '—'],
            ['Visit Type',    visit_label],
            ['Visit Date',    str(report.visit_date)],
            ['Status',        report.get_status_display() if hasattr(report, 'get_status_display') else report.status],
        ]))

    story.append(Spacer(1, 8))

    if is_bcp:
        # ── BCP Facilitation & Accountability Sections ──────────────────────────
        if getattr(report, 'support_provided', None):
            story.extend(_section(s, '1. Field Engagement & Enterprise Participants', report.support_provided))

        milestones_html = (
            "<b>[✓] Milestone 1: Operational Baseline & Cash Runway Calculated</b> — Verified monthly revenue, fixed/variable costs, and survival runway.<br/>"
            "<b>[✓] Milestone 2: Business Impact Analysis (BIA) Completed</b> — Mapped critical business functions and agreed Maximum Tolerable Downtime (MTD).<br/>"
            "<b>[✓] Milestone 3: Participatory Risk Assessment Scored</b> — Scored Likelihood × Impact ranking with enterprise owner and key staff.<br/>"
            "<b>[✓] Milestone 4: Disruption Response Protocols Co-Designed</b> — Agreed incident lead, notification scripts, and emergency backup contacts.<br/>"
            "<b>[✓] Milestone 5: 90-Day Operational Action Plan Committed</b> — Established phased 30/60/90-day actions with dedicated person and budget."
        )
        story.append(Spacer(1, 4))
        story.append(Paragraph('2. Facilitation Process Milestones Completed', s['sectiontitle']))
        story.append(Paragraph(milestones_html, s['body']))

        engagement_parts = []
        if getattr(report, 'coaching_focus_area', None):
            engagement_parts.append(f"<b>Key Engagement Areas Addressed:</b> {report.coaching_focus_area}")
        narrative = (report.business_overview or report.stated_purpose or '').strip()
        if narrative:
            engagement_parts.append(narrative)
        story.extend(_section(s, '3.1 Owner & Team Engagement Reality', '<br/><br/>'.join(engagement_parts) if engagement_parts else '—'))

        if getattr(report, 'concrete_takeaway', None):
            story.extend(_section(s, '3.2 The Acid Test — Concrete Operational Change', report.concrete_takeaway))
        story.extend(_section(s, '3.3 Primary Residual Vulnerability Observed', report.challenges_identified))

        story.extend(_section(s, '4.1 Agreed 90-Day Owner Commitments', report.action_plan))
        story.extend(_section(s, '4.2 Strategic Follow-Up Recommendations for PRUDEV II', report.recommendations))

        owner_ack_html = (
            f"<b>Enterprise Owner / Manager Acknowledgment — {msme.business_name}</b><br/>"
            f"• Facilitation was conducted on-site at business premises: <b>[✓] YES</b>&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;"
            f"• 90-Day Action Plan reviewed and agreed: <b>[✓] YES</b><br/>"
            f"Owner / Manager: <b>{msme.owner_name or '—'}</b> &nbsp;&nbsp;&nbsp;&nbsp; Signature: ___________________________ &nbsp;&nbsp;&nbsp;&nbsp; Date: _______________"
        )
        story.append(Spacer(1, 6))
        story.append(Paragraph(owner_ack_html, s['meta']))
    else:
        # 1. Objectives & Stated Purpose
        if getattr(report, 'stated_purpose', None):
            story.extend(_section(s, 'Stated Purpose (Opening Alignment)', report.stated_purpose))
        elif getattr(report, 'visit_objectives', None):
            story.extend(_section(s, 'Objectives of this visit', report.visit_objectives))

        # 2. Context / business status
        story.extend(_section(s, 'Business status observed', report.business_overview))

        # 3. Data quality (annual_review only)
        if is_annual:
            dq_lines = []
            confidence = getattr(report, 'data_confidence_level', '')
            conf_labels = {
                'confirmed':        'Confirmed — figures from actual records',
                'mostly_confident': 'Mostly confident — minor estimates only',
                'mixed':            'Mixed — owner unsure on several items',
                'largely_estimated':'Largely estimated — few actual records',
                'unreliable':       'Unreliable — mostly guessing',
            }
            if confidence:
                dq_lines.append(f'Data confidence: {conf_labels.get(confidence, confidence)}')
            records_sighted = getattr(report, 'records_sighted', None)
            if records_sighted is not None:
                dq_lines.append(f'Physical records sighted: {"Yes" if records_sighted else "No"}')
            if dq_lines:
                story.extend(_section(s, 'Data quality summary', ' | '.join(dq_lines)))
            if getattr(report, 'owner_certainty_observation', None):
                story.extend(_section(s, 'Owner certainty & confidence observations',
                                      report.owner_certainty_observation))
            if getattr(report, 'data_collection_challenges', None):
                story.extend(_section(s, 'Data collection challenges',
                                      report.data_collection_challenges))

        # 4. Support delivered & tools (not for annual_review)
        if not is_annual:
            if getattr(report, 'advice_delivered', None):
                story.extend(_section(s, 'Immediate Advice Delivered on the Spot', report.advice_delivered))
            story.extend(_section(s, 'Support provided', report.support_provided))
            if getattr(report, 'tools_provided', None):
                story.extend(_section(s, 'Tools & materials provided', report.tools_provided))

        # 5. Outcomes / key findings & Concrete Takeaway
        if getattr(report, 'concrete_takeaway', None):
            story.extend(_section(s, 'One Concrete Change (What MSME Does Differently)', report.concrete_takeaway))
        story.extend(_section(s, 'Key findings & outcomes', report.key_achievement))
        story.extend(_section(s, 'Challenges identified',   report.challenges_identified))

        # 6. Next steps & Visible Agreement
        if getattr(report, 'msme_visible_next_step', None):
            story.extend(_section(s, 'Visible Next Step Agreed with Owner', report.msme_visible_next_step))
        story.extend(_section(s, 'Business owner actions',  report.action_plan))
        story.extend(_section(s, 'BGE follow-up actions',   report.recommendations))
        story.extend(_section(s, 'Additional notes',         report.additional_notes))

    story.append(Spacer(1, 12))

    story.append(_sig_block(
        s, bge,
        signed_date=getattr(report, 'updated_at', None),
        reviewer_label='Endorsed by — For GOPA Pro / PRUDEV II Programme',
        reviewer_name=endorser_name,
        reviewer_position=endorser_position,
    ))

    doc.build(story, onFirstPage=_header, onLaterPages=_header)
    buf.seek(0)
    return buf


def render_group_report(report):
    """Build a styled PDF for one GroupReport."""
    s = _styles()
    buf, doc = _build_doc()
    story = []

    group = report.group

    story.append(Paragraph(_safe_html(f'Group Report — {group.name}'), s['h1']))
    sess = f'Session {report.session_number}' if report.session_number else 'Group session'
    story.append(Paragraph(_safe_html(f'{sess} · {report.visit_date}'), s['sub']))

    story.append(_kv_table([
        ['Group',         group.name],
        ['Description',   group.description or '—'],
        ['Team Lead',     report.team_lead.name if report.team_lead else (group.team_lead.name if group.team_lead else '—')],
        ['Members',       ', '.join(m.name for m in group.members.all()) or '—'],
        ['Session',       (str(report.session_number) if report.session_number else '—')],
        ['Visit Date',    str(report.visit_date)],
        ['Status',        report.get_status_display() if hasattr(report, 'get_status_display') else report.status],
    ]))

    # Group-level objectives banner
    if group.objectives:
        story.append(Spacer(1, 6))
        story.append(Paragraph('Group objectives', s['sectiontitle']))
        story.append(Paragraph(_safe_html(group.objectives), s['body']))

    # MSMEs supported
    msmes = list(report.msmes_supported.all())
    if msmes:
        story.append(Spacer(1, 4))
        story.append(Paragraph(f'MSMEs supported ({len(msmes)})', s['sectiontitle']))
        rows = [['#', 'Business Name', 'Code', 'District', 'Town']]
        for i, m in enumerate(msmes, start=1):
            rows.append([
                str(i), m.business_name, m.msme_code or '—',
                m.state or '—', m.city or '—',
            ])
        t = Table(rows, hAlign='LEFT', colWidths=[12 * mm, 70 * mm, 32 * mm, 28 * mm, 28 * mm], repeatRows=1)
        t.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), NAVY),
            ('TEXTCOLOR',  (0, 0), (-1, 0), HexColor('#FFFFFF')),
            ('FONT',       (0, 0), (-1, 0), FONT_BOLD, 9),
            ('FONT',       (0, 1), (-1, -1), FONT_REGULAR, 9),
            ('LINEBELOW',  (0, 0), (-1, -1), 0.25, LIGHT_GREY),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
            ('TOPPADDING',    (0, 0), (-1, -1), 6),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1), [HexColor('#FFFFFF'), HexColor('#FAFAFA')]),
        ]))
        story.append(t)

    story.append(Spacer(1, 8))

    sections = [
        ('Session overview',          report.session_overview),
        ('Challenges identified',     report.challenges_identified),
        ('Interventions delivered',   report.interventions_delivered),
        ('Outcomes achieved',         report.outcomes_achieved),
        ('Next steps',                report.next_steps),
        ('Additional notes',          report.additional_notes),
    ]
    for title, body in sections:
        story.extend(_section(s, title, body))

    story.append(Spacer(1, 12))
    team_lead = report.team_lead if report.team_lead else (group.team_lead if group.team_lead else None)
    story.append(_sig_block(
        s, team_lead,
        reviewer_label='For GOPA Pro / PRUDEV II Programme',
        sig_label='Team Lead Signature',
    ))

    doc.build(story, onFirstPage=_header, onLaterPages=_header)
    buf.seek(0)
    return buf


def render_work_order(work_order):
    """Build a styled PDF for one WorkOrder (PRUDEV II template)."""
    import os
    from reportlab.platypus import Image as RLImage, KeepTogether

    s = _styles()
    buf, doc = _build_doc()
    story = []

    bge = work_order.bge

    story.append(Paragraph('WORK ORDER', s['h1']))
    story.append(Paragraph(
        f'{work_order.get_work_order_type_display()} · {work_order.work_order_number}',
        s['sub'],
    ))
    if work_order.work_order_type == 'bge_business_diagnostics':
        story.append(Spacer(1, 4))
        story.append(Paragraph(
            f'Pursuant to the Service Contract dated 12th day of October 2026 between GOPA AFC and <b>{_safe_html(bge.name)}</b>, this Work Order is issued under the PRUDEV II Project framework.',
            ParagraphStyle('pursuant', parent=s['body'], fontSize=9, leading=13, fontName=FONT_ITALIC, textColor=HexColor('#333333')),
        ))
        story.append(Spacer(1, 4))

    meta_rows = [
        ['Work Order #',    work_order.work_order_number or '—'],
        ['Project',         work_order.project_name or '—'],
        ['Type',            work_order.get_work_order_type_display()],
        ['Issue Date',      str(work_order.issue_date)],
        ['BGE',             bge.name],
        ['BGE Code',        bge.bge_code or '—'],
    ]
    if work_order.supported_bge:
        meta_rows.append(['Supported Primary BGE', f"{work_order.supported_bge.name} ({work_order.supported_bge.bge_code or 'No code'})"])
    if work_order.technical_area or work_order.work_order_type == 'bge_technical_co_assignment':
        meta_rows.append(['Technical Capacity Area', work_order.technical_area or bge.top_skills or 'Specialist Advisory'])
    meta_rows.extend([
        ['Email',           bge.email or '—'],
        ['Location',        work_order.location or '—'],
        ['Duration',        work_order.duration or '—'],
        ['Start Date',      str(work_order.start_date) if work_order.start_date else '—'],
        ['End Date',        str(work_order.end_date) if work_order.end_date else '—'],
    ])
    story.append(_kv_table(meta_rows))

    story.append(Spacer(1, 8))

    story.append(Paragraph('SCHEDULE 1 — SCOPE OF WORK', s['sectiontitle']))
    story.extend(_section(s, 'Objective', work_order.objective))

    if work_order.key_tasks:
        story.append(Paragraph('Key Tasks', s['sectiontitle']))
        for line in work_order.key_tasks.splitlines():
            line = line.strip()
            if line:
                story.append(Paragraph(
                    _safe_html(line),
                    ParagraphStyle('task', parent=s['body'], leftIndent=10),
                ))

    deliverables = work_order.deliverables_json or []
    if deliverables:
        story.append(Spacer(1, 6))
        story.append(Paragraph('Deliverables', s['sectiontitle']))
        cell_style = ParagraphStyle('del_cell', parent=s['body'],
                                    fontSize=9, leading=12, spaceAfter=0)
        hdr_style  = ParagraphStyle('del_hdr',  parent=cell_style,
                                    fontName=FONT_BOLD,
                                    textColor=HexColor('#FFFFFF'))
        rows = [[
            Paragraph('#',           hdr_style),
            Paragraph('Description', hdr_style),
            Paragraph('Due Date',    hdr_style),
        ]]
        for d in deliverables:
            rows.append([
                Paragraph(str(d.get('task_num', '')),      cell_style),
                Paragraph(_safe_html(d.get('description', '')), cell_style),
                Paragraph(_safe_html(str(d.get('due_date', '—'))), cell_style),
            ])
        # Col widths: # (10mm) | Description (108mm) | Due Date (52mm) = 170mm
        t = Table(rows, hAlign='LEFT',
                  colWidths=[10 * mm, 108 * mm, 52 * mm], repeatRows=1)
        t.setStyle(TableStyle([
            ('BACKGROUND',    (0, 0), (-1, 0),  NAVY),
            ('LINEBELOW',     (0, 0), (-1, -1), 0.25, LIGHT_GREY),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
            ('TOPPADDING',    (0, 0), (-1, -1), 6),
            ('LEFTPADDING',   (0, 0), (-1, -1), 4),
            ('RIGHTPADDING',  (0, 0), (-1, -1), 4),
            ('VALIGN',        (0, 0), (-1, -1), 'TOP'),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1), [HexColor('#FFFFFF'), HexColor('#FAFAFA')]),
        ]))
        story.append(t)

        # Results-Based Payment Matrix — rendered only when outcome fields are present
        outcome_rows = [d for d in deliverables if any(d.get(k) for k in (
            'quantitative_result', 'qualitative_result', 'means_of_verification',
            'unit_rate', 'payment_condition',
        ))]
        if outcome_rows:
            story.append(Spacer(1, 10))
            story.append(Paragraph('SCHEDULE 1A — RESULTS-BASED PAYMENT MATRIX', s['sectiontitle']))
            note_style = ParagraphStyle('rbm_note', parent=s['body'],
                                        fontSize=8, leading=11,
                                        textColor=HexColor('#333333'), spaceAfter=6)
            story.append(Paragraph(
                '<b>A BGE must achieve BOTH:</b> Quantitative Targets = 50% <b>AND</b> '
                'Qualitative Outcomes = 50% to qualify for payment.',
                note_style,
            ))
            sm = ParagraphStyle('rbm_cell', parent=s['body'],
                                fontSize=7.5, leading=10, spaceAfter=0)
            hm = ParagraphStyle('rbm_hdr', parent=sm,
                                fontName=FONT_BOLD,
                                textColor=HexColor('#FFFFFF'))
            matrix_rows = [[
                Paragraph('#',                            hm),
                Paragraph('Quantitative Result Required', hm),
                Paragraph('Qualitative Result Required',  hm),
                Paragraph('Means of Verification',       hm),
                Paragraph('Unit Rate (UGX)',              hm),
                Paragraph('Payment Condition',            hm),
            ]]
            for d in outcome_rows:
                matrix_rows.append([
                    Paragraph(str(d.get('task_num', '')),                       sm),
                    Paragraph(_safe_html(d.get('quantitative_result', '—')),    sm),
                    Paragraph(_safe_html(d.get('qualitative_result', '—')),     sm),
                    Paragraph(_safe_html(d.get('means_of_verification', '—')), sm),
                    Paragraph(_safe_html(str(d.get('unit_rate', '—'))),         sm),
                    Paragraph(_safe_html(d.get('payment_condition', '—')),      sm),
                ])
            # Col widths: # 8 | Quant 38 | Qual 38 | Means 35 | Rate 22 | Condition 29 = 170mm
            mt = Table(matrix_rows, hAlign='LEFT',
                       colWidths=[8*mm, 38*mm, 38*mm, 35*mm, 22*mm, 29*mm], repeatRows=1)
            mt.setStyle(TableStyle([
                ('BACKGROUND',     (0, 0), (-1, 0),  NAVY),
                ('LINEBELOW',      (0, 0), (-1, -1), 0.25, LIGHT_GREY),
                ('BOTTOMPADDING',  (0, 0), (-1, -1), 5),
                ('TOPPADDING',     (0, 0), (-1, -1), 5),
                ('LEFTPADDING',    (0, 0), (-1, -1), 3),
                ('RIGHTPADDING',   (0, 0), (-1, -1), 3),
                ('VALIGN',         (0, 0), (-1, -1), 'TOP'),
                ('ROWBACKGROUNDS', (0, 1), (-1, -1), [HexColor('#FFFFFF'), HexColor('#FAFAFA')]),
            ]))
            story.append(mt)

    # Training Programme — rendered for BCP tool training work orders
    if work_order.work_order_type in ('bcp_tool_facilitation', 'bcp_tool_training'):
        story.append(Spacer(1, 8))
        story.append(Paragraph('TRAINING PROGRAMME', s['sectiontitle']))
        story.append(Paragraph(
            '<b>Training Topic:</b> Business Continuity Plan Tool Training &#x2014; BGE Capacity Building',
            ParagraphStyle('tp_subtitle', parent=s['body'], fontSize=9, spaceBefore=2, spaceAfter=6),
        ))
        bge_name = work_order.bge.name if work_order.bge else '—'
        if work_order.work_order_type == 'bcp_tool_facilitation':
            participants = work_order.participant_bges.all()
            participant_label = ', '.join(b.name for b in participants) if participants else 'All Participating BGEs'
            role_rows = [
                ['Training Topic',   'Business Continuity Plan Tool Training'],
                ['Lead Facilitator', 'Jacob Odur (Senior BGE)'],
                ['Participants',     participant_label],
                ['Role',             'Lead Facilitator'],
            ]
        else:
            role_rows = [
                ['Training Topic',   'Business Continuity Plan Tool Training'],
                ['Lead Facilitator', 'Jacob Odur (Senior BGE)'],
                ['Participant',      bge_name],
                ['Role',             'Participant / Trainee'],
            ]
        story.append(_kv_table(role_rows))
        story.append(Spacer(1, 6))
        _tp_cell  = ParagraphStyle('tp_cell', parent=s['body'], fontSize=9)
        _tp_hdr   = ParagraphStyle('tp_hdr',  parent=s['body'], fontSize=9,
                                   fontName=FONT_BOLD, textColor=HexColor('#FFFFFF'))
        tp_rows = [
            [Paragraph('Session', _tp_hdr), Paragraph('Topic', _tp_hdr), Paragraph('Day / Slot', _tp_hdr)],
            [Paragraph('1', _tp_cell), Paragraph('Orientation on Business Continuity Planning', _tp_cell), Paragraph('Day 1 &#x2014; Morning', _tp_cell)],
            [Paragraph('2', _tp_cell), Paragraph('Facilitate Strategic Business Planning', _tp_cell),      Paragraph('Day 1 &#x2014; Afternoon', _tp_cell)],
            [Paragraph('3', _tp_cell), Paragraph('Enterprise Risk Assessment Exercises', _tp_cell),        Paragraph('Day 2 &#x2014; Morning', _tp_cell)],
            [Paragraph('4', _tp_cell), Paragraph('Evaluate Participant Learning', _tp_cell),               Paragraph('Day 2 &#x2014; Afternoon', _tp_cell)],
        ]
        tp_table = Table(tp_rows, hAlign='LEFT', colWidths=[12 * mm, 108 * mm, 50 * mm], repeatRows=1)
        tp_table.setStyle(TableStyle([
            ('BACKGROUND',    (0, 0), (-1, 0),  NAVY),
            ('LINEBELOW',     (0, 0), (-1, -1), 0.25, LIGHT_GREY),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
            ('TOPPADDING',    (0, 0), (-1, -1), 6),
            ('LEFTPADDING',   (0, 0), (-1, -1), 4),
            ('RIGHTPADDING',  (0, 0), (-1, -1), 4),
            ('VALIGN',        (0, 0), (-1, -1), 'TOP'),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1), [HexColor('#FFFFFF'), HexColor('#FAFAFA')]),
        ]))
        story.append(tp_table)

    # Workshop Programme — rendered for Bankable Documents workshop work orders
    if work_order.work_order_type in ('bge_bankable_docs_training', 'bge_bankable_docs_participant'):
        story.append(Spacer(1, 8))
        story.append(Paragraph('WORKSHOP PROGRAMME', s['sectiontitle']))
        story.append(Paragraph(
            '<b>Workshop Topic:</b> Bankable Documents for MSMEs &amp; BGE Field Feedback Review Workshop',
            ParagraphStyle('bd_subtitle', parent=s['body'], fontSize=9, spaceBefore=2, spaceAfter=6),
        ))
        bge_name = work_order.bge.name if work_order.bge else '—'
        if work_order.work_order_type == 'bge_bankable_docs_training':
            role_rows = [
                ['Workshop Topic',   'Bankable Documents & Field Feedback Review'],
                ['Facilitation Role','Jacob Odur (Senior BGE / Co-Facilitator)'],
                ['Lead Facilitator', 'Lead BDS Expert / PRUDEV II Team'],
                ['Role Description', 'Workshop Co-Facilitator & Field Feedback Moderator'],
            ]
        else:
            role_rows = [
                ['Workshop Topic',   'Bankable Documents & Field Feedback Review'],
                ['Lead Facilitator', 'Lead BDS Expert & Jacob Odur (Co-Facilitator)'],
                ['Participant',      bge_name],
                ['Role Description', 'BGE Participant / Trainee'],
            ]
        story.append(_kv_table(role_rows))
        story.append(Spacer(1, 6))
        _tp_cell  = ParagraphStyle('tp_cell_bd', parent=s['body'], fontSize=9)
        _tp_hdr   = ParagraphStyle('tp_hdr_bd',  parent=s['body'], fontSize=9,
                                   fontName=FONT_BOLD, textColor=HexColor('#FFFFFF'))
        bd_rows = [
            [Paragraph('Day', _tp_hdr), Paragraph('Session & Core Focus', _tp_hdr), Paragraph('Schedule', _tp_hdr)],
            [Paragraph('Day 1', _tp_cell), Paragraph('Bankable Documents: Defining bankability, statutory compliance (URSB/TIN), and financial record reconstruction from informal books.', _tp_cell), Paragraph('29 Sep 2026 &#x2014; Full Day', _tp_cell)],
            [Paragraph('Day 2', _tp_cell), Paragraph('FSP Loan Dossier Packaging &amp; BGE Field Feedback Session: Structuring loan applications, "The Acid Test" field review, and digital tool adoption.', _tp_cell), Paragraph('30 Sep 2026 &#x2014; Full Day', _tp_cell)],
        ]
        bd_table = Table(bd_rows, hAlign='LEFT', colWidths=[18 * mm, 102 * mm, 50 * mm], repeatRows=1)
        bd_table.setStyle(TableStyle([
            ('BACKGROUND',    (0, 0), (-1, 0),  NAVY),
            ('LINEBELOW',     (0, 0), (-1, -1), 0.25, LIGHT_GREY),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
            ('TOPPADDING',    (0, 0), (-1, -1), 6),
            ('LEFTPADDING',   (0, 0), (-1, -1), 4),
            ('RIGHTPADDING',  (0, 0), (-1, -1), 4),
            ('VALIGN',        (0, 0), (-1, -1), 'TOP'),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1), [HexColor('#FFFFFF'), HexColor('#FAFAFA')]),
        ]))
        story.append(bd_table)

    # Training Programme — 3-phase table for the Senior BGE Lead Facilitator
    if work_order.work_order_type == 'bcp_senior_facilitator':
        story.append(Spacer(1, 8))
        story.append(Paragraph('PROGRAMME OVERVIEW', s['sectiontitle']))
        _tp_cell = ParagraphStyle('tp_cell2', parent=s['body'], fontSize=9)
        _tp_hdr  = ParagraphStyle('tp_hdr2',  parent=s['body'], fontSize=9,
                                  fontName=FONT_BOLD, textColor=HexColor('#FFFFFF'))
        phase_rows = [
            [Paragraph('Phase', _tp_hdr), Paragraph('Activities', _tp_hdr), Paragraph('Dates', _tp_hdr), Paragraph('Days', _tp_hdr)],
            [Paragraph('1 — Preparation', _tp_cell),
             Paragraph('BCP Toolkit development, session plan design, BGE briefing', _tp_cell),
             Paragraph('8–14 July 2026', _tp_cell),
             Paragraph('5', _tp_cell)],
            [Paragraph('2 — BGE Capacity Building Training', _tp_cell),
             Paragraph('Facilitate two-day BCP Tool Training for participating BGEs', _tp_cell),
             Paragraph('16–17 July 2026', _tp_cell),
             Paragraph('2', _tp_cell)],
            [Paragraph('3 — MSME Workshop Facilitation', _tp_cell),
             Paragraph('Lead Business Continuity &amp; Strategic Planning workshops — Gulu (21–22 Jul) and Lira (23–24 Jul)', _tp_cell),
             Paragraph('21–24 July 2026', _tp_cell),
             Paragraph('4', _tp_cell)],
            [Paragraph('<b>Total</b>', _tp_cell), Paragraph('', _tp_cell), Paragraph('', _tp_cell), Paragraph('<b>11</b>', _tp_cell)],
        ]
        phase_table = Table(phase_rows, hAlign='LEFT', colWidths=[44 * mm, 82 * mm, 30 * mm, 14 * mm], repeatRows=1)
        phase_table.setStyle(TableStyle([
            ('BACKGROUND',    (0, 0), (-1, 0),  NAVY),
            ('LINEBELOW',     (0, 0), (-1, -1), 0.25, LIGHT_GREY),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
            ('TOPPADDING',    (0, 0), (-1, -1), 6),
            ('LEFTPADDING',   (0, 0), (-1, -1), 4),
            ('RIGHTPADDING',  (0, 0), (-1, -1), 4),
            ('VALIGN',        (0, 0), (-1, -1), 'TOP'),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1), [HexColor('#FFFFFF'), HexColor('#FAFAFA')]),
            ('FONTNAME',      (0, 4), (-1, 4),  FONT_BOLD),
            ('LINEABOVE',     (0, 4), (-1, 4),  0.5, NAVY),
        ]))
        story.append(phase_table)

    # Expected Outcomes — rendered for all Agro-processors Business Continuity work orders
    if work_order.work_order_type in ('agro_biz_continuity', 'bge_bcp_participant_mentor', 'bcp_senior_facilitator'):
        _roman = ['i', 'ii', 'iii', 'iv', 'v', 'vi', 'vii', 'viii', 'ix', 'x']
        story.append(Spacer(1, 8))
        story.append(Paragraph('EXPECTED OUTCOMES', s['sectiontitle']))
        story.append(Paragraph(
            'The Business Growth Expert&#x2019;s technical support will contribute to the following outcomes:',
            ParagraphStyle('outcome_intro', parent=s['body'], fontSize=9, spaceBefore=4, spaceAfter=4),
        ))
        outcome_groups = [
            ('Immediate Outcomes', [
                'Participants demonstrate an improved understanding of Business Continuity Management principles and enterprise resilience.',
                'Agro-processing MSMEs gain practical skills in identifying, assessing, and managing business risks.',
                'Participants acquire the knowledge and confidence to use the Business Continuity Planning (BCP) tool effectively.',
                'Increased awareness of the importance of strategic planning, innovation, and market diversification for sustainable business growth.',
            ]),
            ('Intermediate Outcomes', [
                'Each participating enterprise develops a practical Business Continuity Plan tailored to its operational context.',
                'Participating enterprises develop strategic business growth plans with clear priorities and implementation actions.',
                'Enterprises strengthen preparedness for operational disruptions, climate-related shocks, supply chain interruptions, and market uncertainties.',
                'Improved integration of food safety, quality management, and regulatory compliance into enterprise business strategies.',
                'Enhanced capacity of enterprise owners and managers to make informed strategic and operational decisions.',
            ]),
            ('Long-Term Outcomes', [
                'Agro-processing enterprises demonstrate improved business resilience and continuity during disruptions.',
                'Increased competitiveness and productivity of supported MSMEs.',
                'Improved compliance with food safety and quality standards, enhancing access to domestic and regional markets.',
                'Stronger business performance through innovation, diversification, and strategic investment.',
                'Increased sustainability of agro-processing enterprises, contributing to employment creation, higher incomes, and resilient local economies in Northern Uganda.',
            ]),
        ]
        outcome_item_style = ParagraphStyle('outcome_item', parent=s['body'], fontSize=9, leftIndent=14, spaceBefore=2)
        for heading, items in outcome_groups:
            story.append(Paragraph(f'<b>{heading}</b>', ParagraphStyle('outcome_hd', parent=s['body'], fontSize=10, spaceBefore=6, spaceAfter=2)))
            for i, item in enumerate(items):
                story.append(Paragraph(f'{_roman[i]}. {_safe_html(item)}', outcome_item_style))

    if work_order.work_order_type == 'fi_mobilisation_bcp':
        _roman = ['i', 'ii', 'iii', 'iv', 'v', 'vi', 'vii', 'viii', 'ix', 'x']
        story.append(Spacer(1, 8))
        story.append(Paragraph('EXPECTED OUTCOMES', s['sectiontitle']))
        story.append(Paragraph(
            'The Business Growth Expert&#x2019;s technical support will contribute to the following outcomes:',
            ParagraphStyle('outcome_intro', parent=s['body'], fontSize=9, spaceBefore=4, spaceAfter=4),
        ))
        fi_outcome_groups = [
            ('Immediate Outcomes', [
                'Agro-processors gain a clear understanding of business continuity management and its relevance to their operations.',
                'Each MSME identifies and documents critical business functions and key operational dependencies.',
                'Participants develop awareness of financial and operational risks that threaten business continuity.',
                'Participants understand how financial institutions assess business resilience when evaluating access to finance applications.',
                'Each MSME completes a structured Business Impact Analysis (BIA) for their enterprise.',
            ]),
            ('Intermediate Outcomes', [
                'Each participating agro-processor develops a practical business continuity strategy tailored to their operational context.',
                'Participating MSMEs develop a business operational plan with clear implementation priorities.',
                'Agro-processors improve their preparedness for disruptions including supply chain interruptions, market shocks, and climate-related risks.',
                'Improved documentation of business operations, increasing credibility and readiness for financial institution requirements.',
                'Enhanced capacity to communicate business resilience to financial institutions when applying for access to finance.',
            ]),
            ('Long-Term Outcomes', [
                'Agro-processing enterprises demonstrate improved business resilience and continuity during disruptions.',
                'Improved financial management practices leading to increased eligibility for access to finance products.',
                'Participating MSMEs develop stronger relationships with financial institutions supported by improved documentation and planning.',
                'Increased productivity and sustainability of supported agro-processing enterprises.',
                'Strengthened business performance contributing to employment creation and income growth in Northern Uganda.',
            ]),
            ('Institutional Outcomes', [
                'Increased financial institution confidence in the creditworthiness and operational resilience of PRUDEV II-supported MSMEs.',
                'Improved data and evidence base for PRUDEV II programme reporting on business resilience and access to finance outcomes.',
                'Strengthened coordination between the BDS programme and financial institution partners in Northern Uganda.',
                'PRUDEV II contributes to a model for integrating business continuity into access to finance programming.',
                'Long-term sustainability of enterprise development outcomes through improved MSME institutional capacity.',
            ]),
        ]
        fi_outcome_item_style = ParagraphStyle('fi_outcome_item', parent=s['body'], fontSize=9, leftIndent=14, spaceBefore=2)
        for heading, items in fi_outcome_groups:
            story.append(Paragraph(f'<b>{heading}</b>', ParagraphStyle('fi_outcome_hd', parent=s['body'], fontSize=10, spaceBefore=6, spaceAfter=2)))
            for i, item in enumerate(items):
                story.append(Paragraph(f'{_roman[i]}. {_safe_html(item)}', fi_outcome_item_style))

    story.append(Spacer(1, 8))

    # Expected Outcomes — CSA Rapid Assessment and CSA EOI Data Entry
    if work_order.work_order_type in ('csa_rapid_assessment', 'csa_eoi_data_entry'):
        story.append(Paragraph('EXPECTED OUTCOMES OF THE ASSIGNMENT', s['sectiontitle']))
        if work_order.work_order_type == 'csa_eoi_data_entry':
            CSA_OUTCOMES = [
                ('Data Accuracy & Consolidation', 'Data for all applicants accurately entered, consolidated, and shared in soft copy.'),
                ('Applicant Distribution', 'A clear overview of the number and distribution of applicants by cooperative, district, and region.'),
                ('Technology Demand Insights', 'A better understanding of the most demanded Climate-Smart Agriculture (CSA) technologies for demonstration.'),
                ('Evidence-Based Decision-Making', 'A comprehensive analysis of applicants to support informed selection and decision-making.'),
            ]
        else:
            CSA_OUTCOMES = [
                ('Adoption Status', 'Clear picture of which CSA practices (e.g., agroforestry, water harvesting, conservation tillage) are being implemented and at what scale.'),
                ('Capacity Gaps', 'Identification of weaknesses in technical knowledge or market access that hinder CSA effectiveness.'),
                ('Productivity and Resilience', 'Evidence of improved yields, soil fertility, and water-use efficiency, alongside resilience to droughts, floods, or pests.'),
                ('Economic Benefits', 'Insights into increased incomes, reduced input costs, and improved market competitiveness for CSA products.'),
                ('Social Outcomes', 'Evaluation of inclusivity (youth, women participation), community cohesion, and knowledge-sharing among members.'),
                ('Policy and Scaling Potential', 'Evidence to inform government, NGOs, and cooperatives on where to invest for wider CSA adoption.'),
            ]
        for title, desc in CSA_OUTCOMES:
            story.append(Paragraph(
                f'<b>● {_safe_html(title)}:</b> {_safe_html(desc)}',
                ParagraphStyle('outcome', parent=s['body'], fontSize=9, leftIndent=10, spaceAfter=4),
            ))
        story.append(Spacer(1, 8))

    # Expected Outcomes — rendered for Permanent Assignee Thematic Coaching
    if work_order.work_order_type == 'permanent_assignee_support':
        _roman = ['i', 'ii', 'iii', 'iv', 'v', 'vi', 'vii', 'viii', 'ix', 'x']
        story.append(Spacer(1, 8))
        story.append(Paragraph('EXPECTED OUTCOMES — THEMATIC COACHING & ENTERPRISE GROWTH', s['sectiontitle']))
        story.append(Paragraph(
            'This thematic assignment is designed to deliver demonstrable business growth for permanently assigned MSMEs, '
            'ensuring all visits translate into practical capacity, compliance, and enterprise growth milestones across core thematic areas:',
            ParagraphStyle('pa_intro', parent=s['body'], fontSize=9, spaceBefore=4, spaceAfter=4),
        ))
        pa_outcome_groups = [
            ('Immediate Behavioral & Operational Outcomes', [
                'Every visit delivers at least one concrete operational practice the owner can name and execute immediately (The Acid Test).',
                'Consulting interactions bridge diagnosis and on-the-spot advisory, eliminating the perception of visits as extractive administrative audits.',
                'Every visit opens with a stated mutual purpose and concludes with an agreed next step confirmed via automated SMS Action Handout on the owner\'s phone.',
                'Elimination of off-site form signing; 100% of engagements take place at the MSME business premises with operations observed.',
            ]),
            ('Thematic Enterprise Growth, Compliance & Digital Outcomes', [
                'Assigned MSMEs supported to complete formal registration with the Uganda Registration Services Bureau (URSB).',
                'Acquisition and verification of Tax Identification Numbers (TIN) for both the business entity and individual proprietors.',
                'Active daily adoption of offline/online bookkeeping and sales management tools (ISM Standard/Pro, One Tap POS, Zoho, or structured cashbooks).',
                'Identification and unlocking of enterprise revenue opportunities, customer tracking, and operational cost controls.',
            ]),
            ('Commercial & Institutional Outcomes', [
                'MSMEs validate the consulting value of BDS support by paying service fees / client contributions recorded in the platform.',
                'All visit activities are synchronized in the Visit Planner and Google Calendar, improving BGE availability and preventing scheduling conflicts.',
                'Comprehensive BDS mapping data achieved for GIZ and Ministry of Trade through accurate GPS base pins and verified SME operational statuses.',
            ]),
        ]
        pa_item_style = ParagraphStyle('pa_item', parent=s['body'], fontSize=9, leftIndent=14, spaceBefore=2)
        for heading, items in pa_outcome_groups:
            story.append(Paragraph(f'<b>{heading}</b>', ParagraphStyle('pa_hd', parent=s['body'], fontSize=10, spaceBefore=6, spaceAfter=2)))
            for i, item in enumerate(items):
                story.append(Paragraph(f'{_roman[i]}. {_safe_html(item)}', pa_item_style))
        story.append(Spacer(1, 8))

    # Expected Outcomes — rendered for BGE Technical Co-Assignment Support
    if work_order.work_order_type == 'bge_technical_co_assignment':
        _roman = ['i', 'ii', 'iii', 'iv', 'v', 'vi', 'vii', 'viii', 'ix', 'x']
        story.append(Spacer(1, 8))
        story.append(Paragraph('EXPECTED OUTCOMES — SPECIALIST TECHNICAL CO-ASSIGNMENT & CROSS-COACHING', s['sectiontitle']))
        supported_name = work_order.supported_bge.name if work_order.supported_bge else "the primary BGE"
        tech_title = work_order.technical_area or bge.top_skills or "Specialist Technical Capacity"
        story.append(Paragraph(
            f'This technical co-assignment is deployed to leverage the specialist BGE\'s area of greatest technical capacity '
            f'({_safe_html(tech_title)}) to support {supported_name} and designated MSMEs:',
            ParagraphStyle('tc_intro', parent=s['body'], fontSize=9, spaceBefore=4, spaceAfter=4),
        ))
        tc_outcome_groups = [
            ('Specialized Technical Problem-Solving & Operational Improvements', [
                'Targeted MSMEs receive hands-on diagnostics and concrete technical resolutions addressing critical operational bottlenecks.',
                'Every technical visit translates into immediate capability enhancement passing The Acid Test with measurable operational adjustments.',
                'Implementation and active adoption of practical technical templates, production workflows, compliance checklists, or digital financial tools.',
            ]),
            ('Cross-BGE Knowledge Transfer & Mentorship', [
                f'Structured cross-coaching provided to {supported_name}, equipping them with core advisory frameworks in this technical capacity area.',
                'Primary BGE actively observes and participates in technical demonstrations to ensure post-assignment advisory continuity.',
                'Completion and submission of a Technical Debrief & Handover Note highlighting findings, ongoing gaps, and follow-up recommendations.',
            ]),
            ('Field Governance & Delivery Integrity', [
                'All technical visits synchronized in advance with the primary BGE in the PRUDEV II Visit Planner and Google Calendar.',
                '100% of engagements take place on-site at enterprise business premises with verified GPS pinning and photo documentation.',
                'Submission of verified individual technical visit reports and client-signed timesheets within 48 hours of engagement.',
            ]),
        ]
        tc_item_style = ParagraphStyle('tc_item', parent=s['body'], fontSize=9, leftIndent=14, spaceBefore=2)
        for heading, items in tc_outcome_groups:
            story.append(Paragraph(f'<b>{heading}</b>', ParagraphStyle('tc_hd', parent=s['body'], fontSize=10, spaceBefore=6, spaceAfter=2)))
            for i, item in enumerate(items):
                story.append(Paragraph(f'{_roman[i]}. {_safe_html(item)}', tc_item_style))
        story.append(Spacer(1, 8))

    # Expected Outcomes & Schedule — rendered for Market Activation Event
    if work_order.work_order_type == 'market_activation_mobilisation':
        _roman = ['i', 'ii', 'iii', 'iv', 'v', 'vi', 'vii', 'viii', 'ix', 'x']
        story.append(Spacer(1, 8))
        story.append(Paragraph('SCHEDULE OF REGIONAL MARKET ACTIVATION EVENTS (9:00 AM – 4:00 PM)', s['sectiontitle']))
        story.append(Paragraph(
            'The PRUDEV II consortium (GOPA, Friends Consult, and Farm Africa) is organizing a series of regional '
            'Market Activation Events bringing together MSMEs, cooperative leaders, and Business Development Service Providers. '
            'All sessions run strictly from 9:00 AM to 4:00 PM. Participants attend only the event closest to their enterprise. '
            '<b>Note:</b> Transport refunds are <b>NOT</b> provided to attendees, but meals will be covered on the day.',
            ParagraphStyle('ma_intro', parent=s['body'], fontSize=9, spaceBefore=4, spaceAfter=6),
        ))
        _cell = ParagraphStyle('ma_cell', parent=s['body'], fontSize=8.5, leading=11)
        sched_headers = ['Date', 'Location / District', 'Venue', 'Session Time']
        sched_data = [
            [Paragraph(f'<b>{h}</b>', ParagraphStyle('th', parent=s['body'], fontSize=8.5, textColor=HexColor('#1E293B'))) for h in sched_headers],
            [Paragraph('21-09-2026', _cell), Paragraph('Agago (Patongo)', _cell), Paragraph('Top View Hotel / White House', _cell), Paragraph('9:00 AM – 4:00 PM', _cell)],
            [Paragraph('23-09-2026', _cell), Paragraph('Dokolo', _cell), Paragraph('Exodus Inn', _cell), Paragraph('9:00 AM – 4:00 PM', _cell)],
            [Paragraph('24-09-2026', _cell), Paragraph('Lira City', _cell), Paragraph('Graceville Hotel', _cell), Paragraph('9:00 AM – 4:00 PM', _cell)],
            [Paragraph('25-09-2026', _cell), Paragraph('Kole', _cell), Paragraph('District Hall', _cell), Paragraph('9:00 AM – 4:00 PM', _cell)],
            [Paragraph('28-09-2026', _cell), Paragraph('Nwoya (Koch Goma)', _cell), Paragraph('Vilanova Business Park, SMC Limited', _cell), Paragraph('9:00 AM – 4:00 PM', _cell)],
            [Paragraph('29-09-2026', _cell), Paragraph('Gulu City', _cell), Paragraph('Lamaco White House Hotel', _cell), Paragraph('9:00 AM – 4:00 PM', _cell)],
            [Paragraph('02-10-2026', _cell), Paragraph('Kitgum Municipality', _cell), Paragraph('Kitgum Royal Hotel', _cell), Paragraph('9:00 AM – 4:00 PM', _cell)],
        ]
        sched_table = Table(sched_data, colWidths=[26 * mm, 44 * mm, 68 * mm, 32 * mm], hAlign='LEFT')
        sched_table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), HexColor('#F1F5F9')),
            ('GRID', (0, 0), (-1, -1), 0.5, HexColor('#CBD5E1')),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('TOPPADDING', (0, 0), (-1, -1), 3),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
        ]))
        story.append(sched_table)
        story.append(Spacer(1, 8))

        story.append(Paragraph('EXPECTED OUTCOMES — MSME MOBILISATION & TOOL DEMONSTRATION', s['sectiontitle']))
        ma_outcome_groups = [
            ('Mobilisation Outreach & Confirmed Participation', [
                'Comprehensive outreach and confirmation of assigned MSMEs, cooperative leaders, and BDSPs in the BGE\'s cluster.',
                'Clear dissemination of event objectives, schedule, venue location, and logistics (meals covered, no transport refunds for participants).',
                'Submission of a verified mobilization and confirmed participant list to PRUDEV II management prior to the activation date.',
            ]),
            ('Live Tool Demonstrations & Practical Advisory Solutions', [
                'Delivery of hands-on, live demonstrations of practical business tools (digital marketing, online presence, POS, accounting/cashbooks).',
                'Engagement of MSME proprietors with actionable solutions addressing operational, financial, and marketing bottlenecks.',
                'Direct BGE consultation and guidance on adopting digital bookkeeping and business management systems.',
            ]),
            ('Commercial B2B Linkages & Business Networking', [
                'Facilitating direct linkages connecting local MSMEs with reliable suppliers of raw materials, commercial buyers, and service providers.',
                'Assisting entrepreneurs in exploring business partnerships and negotiating concrete commercial deals during the event.',
            ]),
            ('Field Verification, Reporting & Accountability', [
                'Active on-site facilitation, participant registration verification, and full-day session support from 9:00 AM to 4:00 PM.',
                'Collection and submission of complete, countersigned daily attendance registers and photo evidence of MSME participation.',
                'Submission of a comprehensive post-event mobilization report, countersigned timesheets, and approved invoice.',
            ]),
        ]
        ma_item_style = ParagraphStyle('ma_item', parent=s['body'], fontSize=9, leftIndent=14, spaceBefore=2)
        for heading, items in ma_outcome_groups:
            story.append(Paragraph(f'<b>{heading}</b>', ParagraphStyle('ma_hd', parent=s['body'], fontSize=10, spaceBefore=6, spaceAfter=2)))
            for i, item in enumerate(items):
                story.append(Paragraph(f'{_roman[i]}. {_safe_html(item)}', ma_item_style))
        story.append(Spacer(1, 8))

    story.append(Paragraph('SCHEDULE 2 — PAYMENT TERMS', s['sectiontitle']))
    gross = work_order.rate_per_day * work_order.max_days
    wht   = int(gross * 0.06)
    net   = gross - wht
    story.append(_kv_table([
        ['Daily Rate',    f'UGX {work_order.rate_per_day:,}'],
        ['Maximum Days',  str(work_order.max_days)],
        ['Gross Amount',  f'UGX {gross:,}'],
        ['WHT (6%)',      f'UGX {wht:,}'],
        ['Net Payable',   f'UGX {net:,}'],
        ['Transport',     'Reimbursed at cost' if work_order.transport_reimbursed else 'Not reimbursed'],
    ]))
    if work_order.payment_notes:
        story.extend(_section(s, 'Payment Notes', work_order.payment_notes))

    story.append(Spacer(1, 8))

    if work_order.work_order_type == 'agro_biz_continuity':
        CONDITIONS = [
            'BGE must use standardized PRUDEV II tools and report templates.',
            'All MSME data and business-related information must be treated confidentially.',
            'All outputs and tools remain the property of GOPA Pro.',
            'In line with provisions of Ugandan Income Tax laws, professional fees paid to consultants would be subject to a 6% withholding tax, which would be deducted at the source of payment by GOPA Pro GmbH.',
            'GOPA Pro reserves the right to terminate this Work Order in case of non-performance or breach of contract.',
            'Transport and Accommodation: Distances above 7 km will be reimbursed as per the public transportation rates.',
            'Payment Terms: Monthly, upon submission and approval of all deliverables listed, a duly filled and signed timesheet, an approved invoice, and validation by the Business Development Expert or agro-processing expert.',
        ]
    elif work_order.work_order_type == 'bcp_tool_facilitation':
        CONDITIONS = [
            'The Senior BGE shall facilitate the BCP Tool training with professionalism and in accordance with GOPA Pro and GIZ quality standards.',
            'All training content, session plans, and BCP tool exercises must be reviewed and approved by the BDS Expert before delivery.',
            'The Senior BGE shall submit a Training Report within 5 working days of the training.',
            'Participant feedback must be collected using the approved PRUDEV II feedback instrument at the close of every session.',
            'The Senior BGE is responsible for briefing BGE participants before the training and for monitoring their active engagement throughout.',
            'Fees are conditional on satisfactory delivery of reports, approved training content, and completed feedback analysis.',
            'Transport will be reimbursed upon submission of receipts / fuel log.',
            'The Senior BGE shall maintain confidentiality of all BGE and programme information.',
            'GOPA Pro reserves the right to withhold payment for incomplete or unsatisfactory deliverables.',
            'This work order is subject to the PRUDEV II Programme guidelines and GIZ contract conditions.',
            '6% Withholding Tax (WHT) will be deducted from fees as required by Uganda Revenue Authority regulations.',
        ]
    elif work_order.work_order_type == 'bcp_tool_training':
        CONDITIONS = [
            'The BGE shall attend all BCP Tool training sessions punctually and participate actively throughout.',
            'The BGE shall complete all hands-on exercises and apply the BCP tool to the assigned MSME scenario during training.',
            'A post-training application note must be submitted within 5 working days of the training.',
            'The BGE shall treat all programme materials, MSME data, and training content as confidential.',
            'Fees are conditional on full attendance, active participation, and timely submission of the application note.',
            'Transport will be reimbursed upon submission of receipts / fuel log.',
            'GOPA Pro reserves the right to withhold payment for non-attendance or unsatisfactory participation.',
            'This work order is subject to the PRUDEV II Programme guidelines and GIZ contract conditions.',
            '6% Withholding Tax (WHT) will be deducted from fees as required by Uganda Revenue Authority regulations.',
        ]
    elif work_order.work_order_type == 'bge_bcp_participant_mentor':
        CONDITIONS = [
            'The BGE shall attend the two-day BCP Tool Training (16–17 July 2026) punctually and participate actively throughout all sessions.',
            'The BGE shall complete all hands-on exercises during the training and demonstrate competency in using the Business Continuity Planning (BCP) tool.',
            'The BGE shall provide facilitation support to Agro-processing MSMEs during the Business Continuity & Strategic Planning workshop sessions in Gulu (21–22 July 2026) and Lira (23–24 July 2026).',
            'During Agro-processor workshop sessions, the BGE shall assist participants with risk assessment exercises, provide guidance on the BCP tool, and support the lead facilitator as directed.',
            'The BGE shall treat all MSME data, Agro-processor business information, and programme materials as strictly confidential.',
            'All outputs, tools, and materials produced remain the property of GOPA Pro.',
            'Fees are conditional on full attendance at the training, active facilitation support at both workshop locations (Gulu and Lira), and timely submission of all required reports.',
            'Transport will be reimbursed upon submission of receipts / fuel log. Distances above 7 km will be reimbursed as per public transportation rates.',
            'GOPA Pro reserves the right to withhold payment for non-attendance, inadequate support, or failure to submit required deliverables.',
            'This work order is subject to the PRUDEV II Programme guidelines and GIZ contract conditions.',
            '6% Withholding Tax (WHT) will be deducted from fees as required by Uganda Revenue Authority regulations.',
        ]
    elif work_order.work_order_type == 'bcp_senior_facilitator':
        CONDITIONS = [
            'The Senior BGE shall develop all Business Continuity Planning Toolkit materials to the required PRUDEV II quality standard and submit them for review before the BGE training commences.',
            'All training content, session plans, and BCP tool exercises must be reviewed and approved by the BDS Expert before delivery.',
            'The Senior BGE shall facilitate the BGE capacity building training with professionalism and in accordance with GOPA Pro and GIZ quality standards, ensuring all participating BGEs are equipped to support MSME facilitation.',
            'The Senior BGE shall facilitate MSME workshop sessions in both Gulu and Lira, ensuring structured delivery of risk identification, business process mapping, BCP drafting, and strategic planning activities.',
            'Participant feedback must be collected using the approved PRUDEV II feedback instrument at the close of every session.',
            'A consolidated workshop report covering all three phases must be submitted within 5 working days of the final Lira session.',
            'All MSME data, BGE information, and programme materials must be treated as strictly confidential.',
            'All outputs, tools, and materials produced under this work order remain the property of GOPA Pro.',
            'Fees are conditional on satisfactory completion of all three phases, submission of required reports, and approval by the BDS Expert and Team Leader.',
            'Transport will be reimbursed upon submission of receipts / fuel log. Distances above 7 km will be reimbursed as per public transportation rates.',
            'GOPA Pro reserves the right to withhold payment for incomplete or unsatisfactory deliverables or non-performance.',
            'This work order is subject to the PRUDEV II Programme guidelines and GIZ contract conditions.',
            'Any changes to the scope or schedule require written approval from the Team Leader.',
            '6% Withholding Tax (WHT) will be deducted from fees as required by Uganda Revenue Authority regulations.',
        ]
    elif work_order.work_order_type == 'fi_mobilisation_bcp':
        CONDITIONS = [
            'The BGE must use standardised PRUDEV II tools and report templates only — no custom tools, forms, or approaches may be substituted without written approval from the BDS Expert.',
            'Any MSME that is unwilling or unable to engage must be formally documented in the non-engagement register within 2 working days of the attempted contact, with reasons noted and the Senior BGE notified promptly.',
            'All MSME data, business information, and financial records shared during the assignment must be treated as strictly confidential.',
            'All outputs, tools, documents, and deliverables produced under this work order are the property of GOPA Pro.',
            'GOPA Pro reserves the right to terminate this work order in the event of non-performance, breach of confidentiality, or failure to comply with PRUDEV II programme standards.',
            'Transport costs will be reimbursed upon submission of original receipts. Distances above 7 km will be reimbursed as per public transportation rates.',
            'Payment is made monthly upon submission and approval of all deliverables, a signed timesheet, and an approved invoice, validated by the Business Development Expert.',
            'In line with Ugandan Income Tax laws, professional fees are subject to 6% Withholding Tax (WHT), deducted at source by GOPA Pro GmbH.',
        ]
    elif work_order.work_order_type == 'csa_eoi_data_entry':
        CONDITIONS = [
            'BGE must use only the standardized PRUDEV II tools and templates and submit all reports in the provided formats.',
            'All data and business information must be handled with strict confidentiality.',
            'GOPA Pro retains ownership of all outputs produced under this Work Order.',
            'GOPA Pro reserves the right to terminate this Work Order in cases of non-performance, data mishandling, or breach of any condition above.',
            'Payment will be made within fourteen (14) days upon submission and approval of all deliverables listed above, a duly filled and signed timesheet, and an approved invoice.',
            'In line with Ugandan Income Tax laws, professional fees paid to consultants are subject to 6% Withholding Tax (WHT), which will be deducted at the source of payment by GOPA Pro GmbH.',
        ]
    elif work_order.work_order_type == 'csa_rapid_assessment':
        CONDITIONS = [
            'BGE must use only the standardised PRUDEV II tools and templates and submit all reports in the provided formats. The designated data collection tool for this assignment is the KoboToolbox form at: https://ee-eu.kobotoolbox.org/x/HFlLk5ba',
            'Any farmer group that is unavailable or not interested in participating must be formally documented in the non-engagement register with the reason stated. Undocumented gaps in group engagement will be treated as a performance concern.',
            'All group data and business information must be handled with strict confidentiality.',
            'GOPA Pro retains ownership of all outputs, reports, and data produced under this Work Order.',
            'GOPA Pro reserves the right to terminate this Work Order in cases of non-performance, data mishandling, or breach of any condition above.',
            'Transport costs will be refunded based on public transport rates upon attendance and submission of valid original receipts.',
            'Payment will be made within fourteen (14) days upon submission and approval of all deliverables listed above, a duly filled and signed timesheet, and an approved invoice.',
            'In line with Ugandan Income Tax laws, professional fees paid to consultants are subject to 6% Withholding Tax (WHT), which will be deducted at the source of payment by GOPA Pro GmbH.',
        ]
    elif work_order.work_order_type == 'permanent_assignee_support':
        CONDITIONS = [
            'The BGE shall conduct a minimum of three (3) on-site coaching visits per calendar month for each permanently assigned MSME, providing hands-on business growth advisory and implementation support.',
            'Engagement Integrity & Venue: All visits must take place at the MSME business premises during operational hours. Meeting MSMEs in town or off-site solely to collect signatures on timesheets or administrative forms is strictly prohibited and constitutes grounds for non-payment and contract review.',
            'The 4 Field Reflection Standards: Every visit must (i) open with a stated mutual purpose, (ii) bridge business diagnosis with on-the-spot practical guidance and demonstrations ("diagnose AND advise"), (iii) pass "The Acid Test" by ensuring the MSME owner can name at least one concrete practice they will execute differently, and (iv) conclude with an agreed next step visible to the owner and confirmed via the automated SMS Action Handout.',
            'Thematic Support & Formalization Milestones: The BGE is responsible for actively guiding assigned MSMEs across key enterprise growth themes, specifically driving formal business registration (URSB), Tax Identification Numbers (TIN), and operationalization of digital/bookkeeping tools (ISM Standard/Pro, One Tap POS, Zoho, or cashbooks) to build formal, bankable business records.',
            'Visit Planning & Calendar Sync: BGEs must schedule all planned visits in the PRUDEV II Visit Planner and maintain active synchronization with Google Calendar. Unscheduled or retrospective visit reporting without prior calendar planning is subject to verification.',
            'GPS Verification & MSME Status Mapping: The BGE shall record the enterprise base GPS location ("set my GPS pin") and keep MSME operational statuses (Active, Inactive, Closed, Unreachable) updated in the system to support GIZ and Ministry of Trade BDS mapping.',
            'Individual Visit Reporting: A separate, comprehensive visit report must be submitted in the PRUDEV II portal for every individual MSME visit within 48 hours of completion. Consolidating or bundling multiple visits into a single report is strictly prohibited.',
            'BDS Value Validation & Client Contributions: The BGE shall actively discuss the commercial value of advisory services with MSME owners and record any BDS client service fees or cost-sharing contributions generated in the platform.',
            'Confidentiality & Data Protection: All MSME financial statements, business records, and personal proprietor data must be treated with strict professional confidentiality.',
            'Deliverables & Timesheets: Payment of professional fees is strictly contingent upon submission and approval of detailed individual visit reports, an end-of-month milestone summary report, client-signed timesheets verifying physical on-site visits, and photographic proof of engagement.',
            'Transport Reimbursement: Verified travel expenses will be reimbursed in accordance with PRUDEV II public transport rates upon submission of valid receipts or travel logs.',
            'Withholding Tax (WHT): In accordance with Ugandan Income Tax laws, professional fees are subject to 6% Withholding Tax, deducted at source by GOPA Pro GmbH.',
        ]
    elif work_order.work_order_type == 'bge_technical_co_assignment':
        CONDITIONS = [
            'Specialist Technical Scope: The Specialist BGE shall deliver targeted technical coaching exclusively within their designated area of greatest technical capacity, providing hands-on advisory, calculations, and operational demonstrations to designated MSMEs.',
            'Collaborative Cross-Deployment: The Specialist BGE shall work in active partnership with the supported primary BGE, harmonizing visit dates in the PRUDEV II Visit Planner and ensuring the primary BGE participates in sessions for skills transfer and continuity.',
            'Engagement Integrity & On-Site Delivery: All technical advisory sessions must take place at the MSME business premises during operational hours. Off-site meetings or administrative form-signing without on-site technical value delivery is strictly prohibited.',
            'The Acid Test & Tangible Actions: Every technical visit must pass "The Acid Test", verifying that the MSME proprietor can articulate and independently execute at least one concrete operational improvement resulting from the session.',
            'Tool & Framework Adoption: The Specialist BGE is responsible for embedding practical technical tools (e.g. cashbooks, digital POS, quality control templates, production logs, or formal registration documents) into the daily operations of supported MSMEs.',
            'Technical Debrief & Handover Note: At the conclusion of the co-assignment, the Specialist BGE shall submit a structured Technical Handover Note detailing enterprise progress, remaining gaps, and mentoring cues for the primary BGE.',
            'Visit Reporting & Verification: An individual comprehensive visit report must be submitted in the PRUDEV II portal for each enterprise session within 48 hours, supported by GPS base pinning and photo documentation.',
            'Timesheets & Invoicing: Release of professional fees is strictly contingent upon submission and approval of detailed visit reports, the Technical Handover Note, countersigned client timesheets, and an approved invoice.',
            'Transport Reimbursement: Travel expenses will be reimbursed in accordance with PRUDEV II public transport rates upon submission of valid travel receipts or logs.',
            'Withholding Tax (WHT): In accordance with Ugandan Income Tax laws, professional fees are subject to 6% Withholding Tax, deducted at source by GOPA Pro GmbH.',
        ]
    elif work_order.work_order_type == 'market_activation_mobilisation':
        CONDITIONS = [
            'Mobilisation Scope & Target Outreach: The BGE shall mobilise MSME proprietors, enterprise managers, cooperative leaders, and Business Development Service Providers within their designated district/cluster to attend the regional Market Activation Event.',
            'Event Attendance & Full-Day On-Site Facilitation: All activation sessions run strictly from 9:00 AM to 4:00 PM. The BGE must be physically present on-site at their designated cluster venue throughout the session to support registration, guide participants, and provide direct BGE advisory.',
            'Transparent Participant Communication & Logistics: The BGE must clearly inform all mobilised participants that meals will be covered on the day, but transport refunds will NOT be provided to attendees. Participants must attend only the event closest to them.',
            'Live Business Tool Demonstrations: The BGE shall actively demonstrate practical business solutions and tools (digital marketing, online presence, POS systems, accounting/cashbooks, and financial management tools) to visiting MSMEs, ensuring proprietors observe practical applications for their businesses.',
            'B2B Linkage & Commercial Deal Facilitation: The BGE shall facilitate business networking between MSMEs, suppliers, buyers, and BDSPs, supporting participants to explore raw material sources, negotiate commercial deals, and establish supply relationships.',
            'Registration & Attendance Verification: The BGE shall coordinate registration at the venue entrance, ensuring all attendees sign the official PRUDEV II attendance register with contact and enterprise details.',
            'Deliverables & Payment Release: Release of professional fees is strictly contingent upon: (i) submission of the verified mobilisation and confirmed attendee list, (ii) full-day on-site facilitation evidenced by photo documentation and signed attendance sheets, (iii) post-event summary report, and (iv) client-countersigned timesheets and invoice.',
            'BGE Travel Reimbursement: Verified travel expenses incurred by the BGE will be reimbursed in accordance with PRUDEV II approved public transport rates upon submission of valid travel receipts or logs.',
            'Withholding Tax (WHT): In accordance with Ugandan Income Tax laws, professional fees are subject to 6% Withholding Tax, deducted at source by GOPA Pro GmbH.',
        ]
    elif work_order.work_order_type == 'bge_bankable_docs_training':
        CONDITIONS = [
            'Curriculum & Session Preparation: The Consultant shall prepare and submit a high-quality Inception Note and Session Curriculum Package covering MSME credit readiness, bank-standard documentation (URSB, TIN, cashbooks, financial statements), and FSP loan packaging prior to workshop delivery.',
            'Co-Facilitation Delivery: The Consultant shall co-deliver two (2) full days of interactive workshop sessions in close coordination with the Lead BDS Facilitator, guiding BGEs through realistic loan appraisal simulations and dossier evaluations.',
            'BGE Field Feedback Moderation: The Consultant shall co-lead the structured BGE Field Feedback Session, systematically examining field coaching dynamics, the rigor of "The Acid Test" verification protocol, and digital tool adoption (One Tap POS, ISM, Zoho).',
            'Attendance & Quality Verification: Daily attendance registers must be signed by 100% of participating BGEs and countersigned by the Lead BDS Facilitator and Team Leader.',
            'Post-Session Synthesis & Reporting: A consolidated workshop and field feedback report synthesizing participant learning, field coaching challenges, and actionable management recommendations must be submitted within 3 days of session completion.',
            'Invoicing & Timesheets: Release of professional fees (5 days @ UGX 80,000/day) is strictly contingent upon submission and approval of the final report, countersigned timesheets, and an approved invoice.',
            'Transport Reimbursement: Verified travel expenses incurred will be reimbursed in accordance with approved PRUDEV II transport rates upon submission of valid claims.',
            'Withholding Tax (WHT): In accordance with Ugandan Income Tax regulations, professional fees are subject to 6% Withholding Tax, deducted at source by GOPA Pro GmbH.',
        ]
    elif work_order.work_order_type == 'bge_bankable_docs_participant':
        CONDITIONS = [
            'Workshop Attendance & Punctuality: The BGE shall attend both days of the Bankable Documents & Field Feedback Workshop (29–30 September 2026) punctually and participate actively throughout all sessions.',
            'Attendance Verification: Daily attendance registers must be signed in person on each workshop day. Unexcused absence or partial attendance will result in forfeiture of the daily professional allowance.',
            'Simulation Exercises: The BGE shall complete all hands-on bankability simulations, case studies, and mock enterprise dossiers assigned during the training.',
            'Field Feedback Contribution: The BGE shall actively contribute constructive insights and ground-level field observations during the BGE Feedback Review Session, addressing coaching bottlenecks and digital tool adoption.',
            'Post-Workshop Action Plan: The BGE shall submit an Individual MSME Portfolio Action Plan within three (3) working days of workshop completion.',
            'Travel Reimbursement: Verified travel expenses incurred will be reimbursed in accordance with approved PRUDEV II transport rates upon submission of valid travel claims.',
            'Professional Fee Disbursement: Release of professional fees (2 days @ UGX 60,000/day) is contingent upon verified attendance, satisfactory completion of simulations, and submission of the action plan.',
            'Withholding Tax (WHT): In accordance with Ugandan Income Tax regulations, professional fees are subject to 6% Withholding Tax, deducted at source by GOPA Pro GmbH.',
        ]
    elif work_order.work_order_type == 'bds_manual_module':
        CONDITIONS = [
            'The Consultant shall develop all BDS Manual Additional Module content to the required PRUDEV II quality standard, incorporating current PPDA guidelines, public procurement procedures, and URA 2026 regulatory changes.',
            'All drafted content must be reviewed and approved by the BDS Expert and Team Leader before the finalised module is printed or distributed.',
            'The Consultant shall deliver DCO training in Gulu and Lira (1st week of September 2026) using the developed training materials and shall ensure sessions are practical, participatory, and calibrated to the DCO audience.',
            'Participant feedback must be collected using the approved PRUDEV II feedback instrument at the close of each training day and included in the post-training report.',
            'The Consultant shall treat all PRUDEV II programme information, MSME data, and BGE/DCO contact information as strictly confidential.',
            'All outputs, modules, training materials, and documents produced under this work order are the intellectual property of GOPA Pro and shall not be reproduced, shared, or distributed beyond PRUDEV II without prior written approval.',
            'Phase 1 fees shall be released upon approval of the finalised BDS Manual Additional Module (Deliverable 7). Phase 2 fees shall be released upon approval of the post-training report (Deliverable 10).',
            'Transport and accommodation costs for training delivery in Gulu and Lira are reimbursed at actual cost upon submission of original receipts.',
            'GOPA Pro reserves the right to withhold or recover payment for content that is inaccurate, plagiarised, or does not meet PRUDEV II quality standards.',
            'Any changes to the scope, content structure, or training schedule require written approval from the Team Leader.',
            'This work order is subject to the PRUDEV II Programme guidelines and GIZ contract conditions.',
            'In line with Ugandan Income Tax laws, professional fees are subject to 6% Withholding Tax (WHT), which will be deducted at the source of payment by GOPA Pro GmbH.',
        ]
    elif work_order.work_order_type == 'bge_business_diagnostics':
        CONDITIONS = [
            'BGE must use only the standardized PRUDEV II Diagnostic Tool and submit reports in provided formats.',
            'All data and business information must be handled confidentially.',
            'GOPA Pro retains ownership of all outputs.',
            'GOPA Pro reserves the right to terminate this Work Order in cases of non-performance or breach of contract.',
        ]
    elif work_order.work_order_type in ('training_facilitation', 'biz_continuity_workshop'):
        CONDITIONS = [
            'The Senior BGE shall carry out all training facilitation duties with professionalism and in accordance with GOPA Pro and GIZ quality standards.',
            'All training content and session plans must be reviewed and approved by the BDS Expert before delivery.',
            'The Senior BGE shall submit a Training Report within 5 working days of each training session.',
            'Lessons Learnt document must be submitted at the conclusion of the assignment.',
            'Participant feedback must be collected using the approved PRUDEV II feedback instrument at the close of every session.',
            'The Senior BGE is responsible for briefing and preparing assigned BGEs before each session and for monitoring their active participation throughout.',
            'Fees are conditional on satisfactory delivery of reports, approved training content, and completed feedback analysis.',
            'Transport will be reimbursed upon submission of receipts / fuel log.',
            'The Senior BGE shall maintain confidentiality of all MSME, BGE, and programme information.',
            'GOPA Pro reserves the right to withhold payment for incomplete or unsatisfactory deliverables.',
            'This work order is subject to the PRUDEV II Programme guidelines and GIZ contract conditions.',
            'Any changes to the scope or training schedule require written approval from the Team Leader.',
            '6% Withholding Tax (WHT) will be deducted from fees as required by Uganda Revenue Authority regulations.',
        ]
    else:
        CONDITIONS = [
            'The BGE shall carry out the assignment with due diligence and in accordance with GOPA Pro and GIZ standards.',
            'The BGE shall submit field visit reports within 5 working days of each visit.',
            'Fees are conditional on satisfactory delivery of reports and approved deliverables.',
            'Transport will be reimbursed upon submission of receipts / fuel log.',
            'The BGE shall maintain confidentiality of all MSME and programme information.',
            'GOPA Pro reserves the right to withhold payment for incomplete or unsatisfactory deliverables.',
            'This work order is subject to the PRUDEV II Programme guidelines and GIZ contract conditions.',
            'Any changes to the scope require written approval from the Team Leader.',
            '6% Withholding Tax (WHT) will be deducted from fees as required by Uganda Revenue Authority regulations.',
        ]
    story.append(Paragraph('CONDITIONS', s['sectiontitle']))
    for i, cond in enumerate(CONDITIONS, start=1):
        story.append(Paragraph(
            f'{i}. {_safe_html(cond)}',
            ParagraphStyle('cond', parent=s['body'], fontSize=9, leftIndent=10),
        ))

    story.append(Spacer(1, 12))

    # Signature block: team leader left, BGE right — both sides use the same
    # fixed height (SIG_H) so the columns are visually equal even when the TL
    # signature image hasn't been applied yet.
    tl_label = 'On behalf of GOPA AFC' if work_order.work_order_type == 'bge_business_diagnostics' else 'For GOPA Pro / PRUDEV II Programme'
    tl_col = [
        Paragraph(tl_label, s['label']),
        Spacer(1, 4),               # same gap as BGE column before the sig area
        Spacer(1, SIG_H),           # equal-height placeholder, always
        Paragraph('_' * 35, s['body']),
        Paragraph(_safe_html(work_order.team_leader_name or 'Stephen Maxi Opwonya'), s['body']),
        Paragraph(_safe_html(work_order.team_leader_position or 'Team Leader'), s['label']),
        Paragraph(f'Date: {work_order.issue_date}', s['meta']),
    ]

    bge_col = [Paragraph('Accepted by BGE', s['label']), Spacer(1, 4)]
    sig_drawn = False
    # Only embed the BGE signature when they have actually signed — prevents
    # the signature appearing on issued-but-unsigned work order previews.
    if work_order.status == 'signed':
        # Prefer DB-stored bytes (survives Render filesystem wipes), then file path
        if getattr(bge, 'signature_data', None):
            try:
                flat_reader = _flatten_image(bytes(bge.signature_data))
                if flat_reader:
                    bge_col.append(RLImage(flat_reader, width=40 * mm, height=SIG_H, kind='proportional'))
                    sig_drawn = True
            except Exception:
                pass
        if not sig_drawn and bge.signature:
            try:
                sig_path = bge.signature.path
                if os.path.isfile(sig_path):
                    flat_reader = _flatten_image(sig_path)
                    if flat_reader:
                        bge_col.append(RLImage(flat_reader, width=40 * mm, height=SIG_H, kind='proportional'))
                        sig_drawn = True
            except Exception:
                pass
    if not sig_drawn:
        bge_col.append(Spacer(1, SIG_H))

    bge_col += [
        Paragraph('_' * 35, s['body']),
        Paragraph(_safe_html(bge.name), s['body']),
        Paragraph(_safe_html(bge.bge_code or ''), s['label']),
        Paragraph(
            f'Date: {work_order.bge_signed_date}' if work_order.bge_signed_date else 'Date: ___________________________',
            s['meta'],
        ),
    ]

    sig_table = Table([[tl_col, bge_col]], colWidths=[85 * mm, 85 * mm], hAlign='LEFT')
    sig_table.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP')]))
    story.append(KeepTogether([sig_table]))

    doc.build(story, onFirstPage=_header, onLaterPages=_header)
    buf.seek(0)
    return buf


def render_training_report(report):
    """Build a styled PDF for one TrainingReport (lead facilitator)."""
    s = _styles()
    buf, doc = _build_doc()
    story = []

    session = report.session
    bge = report.bge

    mentor_names = [fa.bge.name for fa in session.facilitation_assignments.filter(role='mentor').select_related('bge') if fa.bge]
    msme_count = session.businesses.count()

    story.append(Paragraph(_safe_html(f'Training Report — {session.title}'), s['h1']))
    story.append(Paragraph(f'Lead Training Report · {session.date}', s['sub']))

    story.append(_kv_table([
        ['Session',           session.title],
        ['Date',              str(session.date)],
        ['Location',          session.location or '—'],
        ['Lead BGE',          bge.name if bge else '—'],
        ['Mentor BGEs',       ', '.join(mentor_names) if mentor_names else '—'],
        ['Assigned MSMEs',    f'{msme_count} MSMEs registered' if msme_count else '—'],
        ['Training Dates',    report.training_dates or '—'],
        ['Venue',             report.venue or '—'],
        ['District',          report.district or '—'],
        ['Time Allocation',   report.time_allocation or '—'],
        ['Facilitation Team', report.facilitation_team or '—'],
        ['Status',            report.get_status_display() if hasattr(report, 'get_status_display') else report.status],
    ]))

    story.append(Spacer(1, 8))

    # Participant demographics
    total = (report.participants_male_youth + report.participants_female_youth
             + report.participants_adult_male + report.participants_adult_female)
    demo_rows = [
        ['Male Youth (15–35)', 'Female Youth (15–35)', 'Adult Male (36+)', 'Adult Female (36+)', 'Total'],
        [
            str(report.participants_male_youth),
            str(report.participants_female_youth),
            str(report.participants_adult_male),
            str(report.participants_adult_female),
            str(total),
        ],
    ]
    demo_table = Table(demo_rows, hAlign='LEFT')
    demo_table.setStyle(TableStyle([
        ('BACKGROUND',    (0, 0), (-1, 0), NAVY),
        ('TEXTCOLOR',     (0, 0), (-1, 0), HexColor('#FFFFFF')),
        ('FONT',          (0, 0), (-1, 0), FONT_BOLD, 9),
        ('FONT',          (0, 1), (-1, 1), FONT_REGULAR, 11),
        ('ALIGN',         (0, 0), (-1, -1), 'CENTER'),
        ('VALIGN',        (0, 0), (-1, -1), 'MIDDLE'),
        ('TOPPADDING',    (0, 0), (-1, -1), 6),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
        ('GRID',          (0, 0), (-1, -1), 0.5, LIGHT_GREY),
        ('BACKGROUND',    (4, 1), (4, 1), LIGHT_GREY),
        ('FONT',          (4, 1), (4, 1), FONT_BOLD, 11),
    ]))
    story.append(Paragraph('Participant Demographics', s['sectiontitle']))
    story.append(demo_table)
    story.append(Spacer(1, 10))

    narrative_sections = [
        ('Background & Purpose',                  report.training_purpose),
        ('Session Objectives',                     report.session_objectives),
        ('Activities Delivered',                   report.activities_delivered),
        ('Key Lessons Learnt',                     report.key_lessons),
        ('Growth Support Areas Observed',          report.growth_support_areas),
        ('Key Findings & Critical Issues',         report.key_findings),
        ('BGE Contributions & Development Needs',  report.bge_contributions),
        ('Proposed BDS Actions (Next 3 Months)',   report.bds_actions),
        ('Recommendations',                        report.recommendations),
        ('Next Steps',                             report.next_steps),
        ('Conclusion',                             report.conclusion),
    ]
    for title, body in narrative_sections:
        story.extend(_section(s, title, body))

    # ── Syndicate Breakout & Mentor Reports ──────────────────────────────────
    mentor_reports = list(session.mentor_reports.select_related('bge').all())
    if mentor_reports:
        story.append(Paragraph('Syndicate Breakout & Mentor Reports', s['sectiontitle']))
        for mr in mentor_reports:
            mentor_title = f"Syndicate Mentor: {mr.bge.name if mr.bge else 'Mentor'}"
            lines = []
            if mr.msmes_mentored:
                lines.append(f"<b>MSMEs Mentored:</b> {_safe_html(mr.msmes_mentored)}")
            if mr.mentoring_activities:
                lines.append(f"<b>Activities:</b> {_safe_html(mr.mentoring_activities)}")
            if mr.key_observations:
                lines.append(f"<b>Key Observations:</b> {_safe_html(mr.key_observations)}")
            if mr.challenges:
                lines.append(f"<b>Challenges:</b> {_safe_html(mr.challenges)}")
            if mr.recommendations:
                lines.append(f"<b>Recommendations:</b> {_safe_html(mr.recommendations)}")
            if mr.next_steps:
                lines.append(f"<b>Next Steps:</b> {_safe_html(mr.next_steps)}")
            body = '<br/><br/>'.join(lines) if lines else 'No observations recorded.'
            story.extend(_section(s, mentor_title, body))

    # ── Attendance sheet ──────────────────────────────────────────────────────
    attendances = list(
        session.attendances.select_related('msme').order_by('attendance_date', 'attendee_name')
    )
    if attendances:
        story.append(Paragraph('Attendance Sheet', s['sectiontitle']))

        # Collect unique days; None means single-day session
        days = sorted({a.attendance_date for a in attendances if a.attendance_date}) or [None]
        is_multiday = bool(days[0])

        for day in days:
            day_rows = [a for a in attendances if a.attendance_date == day] if is_multiday else attendances

            if is_multiday:
                story.append(Paragraph(
                    day.strftime('%A, %-d %B %Y') if hasattr(day, 'strftime') else str(day),
                    s['sub'],
                ))

            att_header = ['#', 'Participant Name', 'Enterprise / MSME', 'Phone', 'Sex', 'Age', 'Status', 'Signature']
            att_data = [att_header]
            for i, a in enumerate(day_rows, 1):
                att_data.append([
                    str(i),
                    a.attendee_name or '—',
                    a.msme.business_name if a.msme else 'Walk-in',
                    a.attendee_phone or '—',
                    a.gender or '—',
                    a.age_group or '—',
                    'Host' if a.refugee_status == 'H' else ('Refugee' if a.refugee_status == 'R' else '—'),
                    '',
                ])

            col_widths = [18, 95, 105, 75, 24, 42, 42, 65]
            att_table = Table(att_data, colWidths=col_widths, hAlign='LEFT', repeatRows=1)
            att_table.setStyle(TableStyle([
                ('BACKGROUND',    (0, 0), (-1, 0), NAVY),
                ('TEXTCOLOR',     (0, 0), (-1, 0), HexColor('#FFFFFF')),
                ('FONT',          (0, 0), (-1, 0), FONT_BOLD, 7),
                ('FONT',          (0, 1), (-1, -1), FONT_REGULAR, 8),
                ('ALIGN',         (0, 0), (-1, -1), 'CENTER'),
                ('ALIGN',         (1, 1), (1, -1), 'LEFT'),
                ('ALIGN',         (2, 1), (2, -1), 'LEFT'),
                ('VALIGN',        (0, 0), (-1, -1), 'MIDDLE'),
                ('TOPPADDING',    (0, 0), (-1, -1), 4),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
                ('ROWBACKGROUNDS', (0, 1), (-1, -1), [HexColor('#FFFFFF'), HexColor('#F4F6F9')]),
                ('GRID',          (0, 0), (-1, -1), 0.4, LIGHT_GREY),
                ('LINEBELOW',     (6, 1), (6, -1), 0.4, LIGHT_GREY),
            ]))
            story.append(att_table)
            story.append(Spacer(1, 8))

    story.append(Spacer(1, 12))
    story.append(_sig_block(s, bge, signed_date=report.updated_at))

    doc.build(story, onFirstPage=_header, onLaterPages=_header)
    buf.seek(0)
    return buf


def render_mentor_report(report):
    """Build a styled PDF for one MentorTrainingReport."""
    s = _styles()
    buf, doc = _build_doc()
    story = []

    session = report.session
    bge = report.bge

    lead_assignment = session.facilitation_assignments.filter(role='lead').select_related('bge').first()
    lead_name = lead_assignment.bge.name if lead_assignment and lead_assignment.bge_id else '—'

    story.append(Paragraph(_safe_html(f'Mentor Training Report — {session.title}'), s['h1']))
    story.append(Paragraph(f'Mentor Report · {session.date}', s['sub']))

    story.append(_kv_table([
        ['Session',        session.title],
        ['Date',           str(session.date)],
        ['Location',       session.location or '—'],
        ['Mentor BGE',     bge.name if bge else '—'],
        ['Lead BGE',       lead_name],
        ['Training Dates', report.training_dates or '—'],
        ['Venue',          report.venue or '—'],
        ['Status',         report.get_status_display() if hasattr(report, 'get_status_display') else report.status],
    ]))

    story.append(Spacer(1, 8))

    narrative_sections = [
        ('Mentoring Activities',          report.mentoring_activities),
        ('MSMEs Specifically Supported',  report.msmes_mentored),
        ('Key Observations',              report.key_observations),
        ('Challenges Encountered',        report.challenges),
        ('Recommendations',               report.recommendations),
        ('Next Steps',                    report.next_steps),
    ]
    for title, body in narrative_sections:
        story.extend(_section(s, title, body))

    story.append(Spacer(1, 12))
    story.append(_sig_block(s, bge, signed_date=report.updated_at))

    doc.build(story, onFirstPage=_header, onLaterPages=_header)
    buf.seek(0)
    return buf


def render_participant_training_report(report):
    """Build a styled PDF for one BGEParticipantTrainingReport."""
    s = _styles()
    buf, doc = _build_doc()
    story = []
    bge = report.bge

    title_text = report.training_title or 'BGE Participant Training Report'
    story.append(Paragraph(_safe_html(f'BGE Participant Training Report — {title_text}'), s['h1']))
    story.append(Paragraph('Training Participation Report (BGE as Learner)', s['sub']))

    story.append(_kv_table([
        ['Training Title',   report.training_title or '—'],
        ['Training Dates',   report.training_dates or '—'],
        ['Venue',            report.venue or '—'],
        ['District',         report.district or '—'],
        ['Facilitator',      report.facilitator_name or '—'],
        ['Reporting BGE',    bge.name if bge else '—'],
        ['Status',           report.get_status_display()],
    ]))

    story.append(Spacer(1, 8))

    for title, body in [
        ('Topics / Modules Covered',        report.topics_covered),
        ('Key Learnings & Insights',        report.key_learnings),
        ('Practical Application with MSMEs', report.practical_application),
        ('MSMEs Used as Practice Subjects', report.msmes_as_test_subjects),
        ('Challenges Encountered',          report.challenges),
        ('Action Plan & Next Steps',        report.action_plan),
    ]:
        story.extend(_section(s, title, body))

    # Attendance register
    attendees = report.attendees or []
    if attendees:
        story.append(Spacer(1, 6))
        story.append(Paragraph('Attendance Register — BGE Participants', s['sectiontitle']))
        tdata = [[
            Paragraph('No.', s['label']),
            Paragraph('Name', s['label']),
            Paragraph('BGE Code', s['label']),
            Paragraph('Phone', s['label']),
            Paragraph('Gender', s['label']),
            Paragraph('Organisation', s['label']),
        ]]
        for i, a in enumerate(attendees, 1):
            tdata.append([
                Paragraph(str(i), s['meta']),
                Paragraph(_safe_html(a.get('name', '')), s['meta']),
                Paragraph(_safe_html(a.get('bge_code', '')), s['meta']),
                Paragraph(_safe_html(a.get('phone', '')), s['meta']),
                Paragraph(_safe_html(a.get('gender', '')), s['meta']),
                Paragraph(_safe_html(a.get('organisation', '')), s['meta']),
            ])
        t = Table(tdata, colWidths=[10*mm, 45*mm, 25*mm, 30*mm, 15*mm, 42*mm], hAlign='LEFT')
        t.setStyle(TableStyle([
            ('BACKGROUND',    (0, 0), (-1, 0), NAVY),
            ('TEXTCOLOR',     (0, 0), (-1, 0), HexColor('#FFFFFF')),
            ('FONTNAME',      (0, 0), (-1, 0), FONT_BOLD),
            ('FONTSIZE',      (0, 0), (-1, -1), 8),
            ('GRID',          (0, 0), (-1, -1), 0.3, LIGHT_GREY),
            ('VALIGN',        (0, 0), (-1, -1), 'TOP'),
            ('TOPPADDING',    (0, 0), (-1, -1), 4),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
            ('LEFTPADDING',   (0, 0), (-1, -1), 5),
            ('RIGHTPADDING',  (0, 0), (-1, -1), 5),
            *[('BACKGROUND', (0, i), (-1, i), LIGHT_GREY) for i in range(2, len(tdata), 2)],
        ]))
        story.append(t)

    story.append(Spacer(1, 12))
    story.append(_sig_block(s, bge, signed_date=report.updated_at))

    doc.build(story, onFirstPage=_header, onLaterPages=_header)
    buf.seek(0)
    return buf


# ─────────────────────────────────────────────────────────────────────────────
# Quarterly / Programme-period summary report
# ─────────────────────────────────────────────────────────────────────────────

VISIT_LABELS_Q = {
    'data_update':      'Data Collection',
    'one_on_one':       'One-on-One Visit',
    'training':         'Training Visit',
    'coaching':         'Business Coaching',
    'annual_review':    'Annual Review',
    'initial':          'Initial Assessment',
    'followup':         'Follow-up Visit',
    'final':            'Final Assessment',
    'mentoring':        'Mentoring Session',
    'quarterly_review': 'Quarterly Review',
}


def _qr_styles():
    base = getSampleStyleSheet()
    NAVY2 = HexColor('#162A3A')
    MID   = HexColor('#2B5278')
    GREY2 = HexColor('#555555')
    return {
        'title':   ParagraphStyle('qrt',  fontName=FONT_BOLD, fontSize=17,
                                  textColor=NAVY2, alignment=TA_CENTER, spaceAfter=2, leading=22),
        'sub':     ParagraphStyle('qrs',  fontName=FONT_REGULAR, fontSize=10,
                                  textColor=GREY2, alignment=TA_CENTER, spaceAfter=2),
        'h1':      ParagraphStyle('qrh1', fontName=FONT_BOLD, fontSize=12,
                                  textColor=NAVY2, spaceBefore=12, spaceAfter=4, leading=16),
        'body':    ParagraphStyle('qrb',  fontName=FONT_REGULAR, fontSize=9.5,
                                  leading=14, spaceAfter=4, alignment=TA_JUSTIFY),
        'th':      ParagraphStyle('qrth', fontName=FONT_BOLD, fontSize=8.5,
                                  textColor=HexColor('#FFFFFF'), alignment=TA_CENTER, leading=11),
        'td':      ParagraphStyle('qrtd',  fontName=FONT_REGULAR, fontSize=8.5, leading=11),
        'tdc':     ParagraphStyle('qrtdc', fontName=FONT_REGULAR, fontSize=8.5, leading=11,
                                  alignment=TA_CENTER),
        'tdb':     ParagraphStyle('qrtdb', fontName=FONT_BOLD, fontSize=8.5, leading=11),
        'bge_hdr': ParagraphStyle('qrbh', fontName=FONT_BOLD, fontSize=9.5,
                                  textColor=HexColor('#FFFFFF'), backColor=MID, leading=14,
                                  spaceBefore=6, spaceAfter=2),
    }


def _qr_table(data, cws, hrows=1, extra_cmds=()):
    """Build a styled quarterly-report table.  Pass ``extra_cmds`` for per-table
    style overrides instead of reaching into ReportLab private state afterwards."""
    NAVY2 = HexColor('#162A3A')
    t = Table(data, colWidths=cws, repeatRows=hrows)
    cmds = [
        ('BACKGROUND',    (0, 0), (-1, hrows-1), NAVY2),
        ('TEXTCOLOR',     (0, 0), (-1, hrows-1), HexColor('#FFFFFF')),
        ('FONTNAME',      (0, 0), (-1, hrows-1), FONT_BOLD),
        ('FONTSIZE',      (0, 0), (-1, -1), 8.5),
        ('LEADING',       (0, 0), (-1, -1), 11),
        ('TOPPADDING',    (0, 0), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
        ('LEFTPADDING',   (0, 0), (-1, -1), 5),
        ('RIGHTPADDING',  (0, 0), (-1, -1), 5),
        ('GRID',          (0, 0), (-1, -1), 0.3, HexColor('#CCCCCC')),
        ('VALIGN',        (0, 0), (-1, -1), 'TOP'),
        ('ALIGN',         (0, 0), (-1, hrows-1), 'CENTER'),
    ]
    for i in range(hrows, len(data)):
        if i % 2 == 0:
            cmds.append(('BACKGROUND', (0, i), (-1, i), HexColor('#F5F5F5')))
    cmds.extend(extra_cmds)
    t.setStyle(TableStyle(cmds))
    return t


def render_quarterly_report(qs, start_date=None, end_date=None, label=''):
    """Generate a programme-period summary PDF from a queryset of MSMEReports.

    Args:
        qs:          Iterable / QuerySet of MSMEReport instances.
        start_date:  datetime.date or None (display only).
        end_date:    datetime.date or None (display only).
        label:       Optional period label, e.g. 'Q2 2026'.

    Returns:
        io.BytesIO with the PDF bytes, seeked to 0.
    """
    from collections import defaultdict, Counter

    NAVY2   = HexColor('#162A3A')
    ACCENT2 = HexColor('#C0392B')
    GREEN   = HexColor('#2E7D32')
    AMBER   = HexColor('#E67E22')
    MID     = HexColor('#2B5278')

    s = _qr_styles()
    reports = list(
        qs.select_related('bge', 'msme')
          .order_by('bge__name', 'msme__business_name', 'visit_date')
    )

    total_reports = len(reports)
    bge_ids  = {r.bge_id  for r in reports}
    msme_ids = {r.msme_id for r in reports}
    dates    = [r.visit_date for r in reports if r.visit_date]

    period_str = label or (f'{min(dates)} to {max(dates)}' if dates else 'All dates')
    start_str  = str(start_date) if start_date else (str(min(dates))  if dates else 'start')
    end_str    = str(end_date)   if end_date   else (str(max(dates))   if dates else 'end')

    by_bge = defaultdict(list)
    for r in reports:
        by_bge[r.bge].append(r)

    buf, doc = _build_doc()
    PAGE_W = A4[0]
    LM = RM = 20 * mm
    CW = PAGE_W - LM - RM
    story = []

    # ── Cover / KPI strip ────────────────────────────────────────────────────
    story.append(Spacer(1, 8))
    story.append(Paragraph('BGE One-on-One Support Summary', s['title']))
    story.append(Paragraph(f'PRUDEV II Programme  ·  Period: {period_str}', s['sub']))
    story.append(Spacer(1, 6))
    story.append(HRFlowable(width='100%', thickness=1.5, color=ACCENT2, spaceAfter=6))

    def _kpi_cell(num_txt, lbl_txt, idx):
        num_s = ParagraphStyle(f'kn{idx}', fontName=FONT_BOLD, fontSize=20,
                               textColor=HexColor('#FFFFFF'), alignment=TA_CENTER, leading=24)
        lbl_s = ParagraphStyle(f'kl{idx}', fontName=FONT_REGULAR, fontSize=8,
                               textColor=HexColor('#FFFFFF'), alignment=TA_CENTER)
        return [Paragraph(num_txt, num_s), Paragraph(lbl_txt, lbl_s)]

    kpi_t = Table([[
        _kpi_cell(str(total_reports),  'Reports Filed',  0),
        _kpi_cell(str(len(bge_ids)),   'BGEs Reporting', 1),
        _kpi_cell(str(len(msme_ids)),  'MSMEs Visited',  2),
        _kpi_cell(f'{start_str[:10]}', f'to {end_str[:10]}', 3),
    ]], colWidths=[CW / 4] * 4)
    kpi_t.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (0, 0), ACCENT2),
        ('BACKGROUND', (1, 0), (1, 0), MID),
        ('BACKGROUND', (2, 0), (2, 0), GREEN),
        ('BACKGROUND', (3, 0), (3, 0), AMBER),
        ('TOPPADDING',    (0, 0), (-1, -1), 10),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 10),
        ('LEFTPADDING',   (0, 0), (-1, -1), 4),
        ('RIGHTPADDING',  (0, 0), (-1, -1), 4),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('ALIGN',  (0, 0), (-1, -1), 'CENTER'),
        ('GRID',   (0, 0), (-1, -1), 0, HexColor('#FFFFFF')),
    ]))
    story.append(kpi_t)
    story.append(Spacer(1, 12))

    # ── Visit-type breakdown table ────────────────────────────────────────────
    story.append(Paragraph('Overview — Reports by Visit Type', s['h1']))
    story.append(HRFlowable(width='100%', thickness=0.8, color=ACCENT2, spaceAfter=4))
    vt_counts = Counter(r.visit_type for r in reports)
    vt_rows = [[
        Paragraph('<b>Visit Type</b>', s['th']),
        Paragraph('<b>Count</b>', s['th']),
        Paragraph('<b>% of Total</b>', s['th']),
    ]]
    for vt, cnt in sorted(vt_counts.items(), key=lambda x: -x[1]):
        pct = f'{100 * cnt / total_reports:.0f}%' if total_reports else '—'
        vt_rows.append([
            Paragraph(VISIT_LABELS_Q.get(vt, vt), s['td']),
            Paragraph(str(cnt), s['tdc']),
            Paragraph(pct, s['tdc']),
        ])
    vt_rows.append([
        Paragraph('<b>TOTAL</b>', s['tdb']),
        Paragraph(f'<b>{total_reports}</b>',
                  ParagraphStyle('vtot', fontName=FONT_BOLD, fontSize=8.5, alignment=TA_CENTER)),
        Paragraph('<b>100%</b>',
                  ParagraphStyle('vp',   fontName=FONT_BOLD, fontSize=8.5, alignment=TA_CENTER)),
    ])
    vt_t = _qr_table(vt_rows, [CW * 0.55, CW * 0.22, CW * 0.23], extra_cmds=[
        ('BACKGROUND', (0, len(vt_rows)-1), (-1, len(vt_rows)-1), NAVY2),
        ('TEXTCOLOR',  (0, len(vt_rows)-1), (-1, len(vt_rows)-1), HexColor('#FFFFFF')),
        ('ALIGN', (1, 0), (-1, -1), 'CENTER'),
    ])
    story.append(vt_t)
    story.append(Spacer(1, 12))

    # ── Per-BGE summary table ─────────────────────────────────────────────────
    story.append(Paragraph('Per-BGE Summary', s['h1']))
    story.append(HRFlowable(width='100%', thickness=0.8, color=ACCENT2, spaceAfter=4))
    bge_rows = [[
        Paragraph('<b>BGE Name</b>', s['th']),
        Paragraph('<b>Reports</b>', s['th']),
        Paragraph('<b>MSMEs</b>', s['th']),
        Paragraph('<b>Visit Types</b>', s['th']),
    ]]
    for bge, rpts in sorted(by_bge.items(), key=lambda x: x[0].name):
        mc = len({r.msme_id for r in rpts})
        vt_str = ', '.join(
            f'{VISIT_LABELS_Q.get(vt, vt)} ({cnt})'
            for vt, cnt in sorted(Counter(r.visit_type for r in rpts).items(), key=lambda x: -x[1])
        )
        bge_rows.append([
            Paragraph(bge.name, s['td']),
            Paragraph(str(len(rpts)), s['tdc']),
            Paragraph(str(mc), s['tdc']),
            Paragraph(vt_str, s['td']),
        ])
    bge_rows.append([
        Paragraph(f'<b>TOTAL — {len(by_bge)} BGEs</b>', s['tdb']),
        Paragraph(f'<b>{total_reports}</b>',
                  ParagraphStyle('btot', fontName=FONT_BOLD, fontSize=8.5, alignment=TA_CENTER)),
        Paragraph(f'<b>{len(msme_ids)}</b>',
                  ParagraphStyle('bmsme', fontName=FONT_BOLD, fontSize=8.5, alignment=TA_CENTER)),
        '',
    ])
    bge_t = _qr_table(bge_rows, [CW * 0.31, CW * 0.12, CW * 0.11, CW * 0.46], extra_cmds=[
        ('BACKGROUND', (0, len(bge_rows)-1), (-1, len(bge_rows)-1), NAVY2),
        ('TEXTCOLOR',  (0, len(bge_rows)-1), (-1, len(bge_rows)-1), HexColor('#FFFFFF')),
        ('ALIGN', (1, 0), (2, -1), 'CENTER'),
    ])
    story.append(bge_t)

    # ── Detailed narratives per BGE ───────────────────────────────────────────
    story.append(Spacer(1, 8))
    story.append(Paragraph('Detailed BGE Activity Narratives', s['h1']))
    story.append(HRFlowable(width='100%', thickness=0.8, color=ACCENT2, spaceAfter=6))

    # Hoist repeated ParagraphStyles out of the inner loops — one object per style is enough
    _s_msmeh = ParagraphStyle('qr_msmeh', fontName=FONT_BOLD, fontSize=9,
                               textColor=MID, spaceBefore=4, spaceAfter=2)
    _s_vrh   = ParagraphStyle('qr_vrh', fontName=FONT_ITALIC, fontSize=8.5,
                               textColor=HexColor('#666666'), spaceBefore=2, spaceAfter=1)
    _s_vrb   = ParagraphStyle('qr_vrb', fontName=FONT_REGULAR, fontSize=8.5,
                               leading=12, spaceAfter=2, leftIndent=8, alignment=TA_JUSTIFY)
    _s_vrn   = ParagraphStyle('qr_vrn', fontName=FONT_ITALIC, fontSize=8.5,
                               textColor=HexColor('#999999'), leftIndent=8, spaceAfter=2)

    for bge, rpts in sorted(by_bge.items(), key=lambda x: x[0].name):
        mc = len({r.msme_id for r in rpts})
        vt_str = ', '.join(
            f'{VISIT_LABELS_Q.get(vt, vt)} ({cnt})'
            for vt, cnt in sorted(Counter(r.visit_type for r in rpts).items(), key=lambda x: -x[1])
        )
        hdr = (
            f'<b>{_safe_html(bge.name)}</b>'
            f'  —  {len(rpts)} report{"s" if len(rpts)!=1 else ""}  |  '
            f'{mc} MSME{"s" if mc!=1 else ""}  |  {_safe_html(vt_str)}'
        )
        bge_block = [Spacer(1, 6), Paragraph(hdr, s['bge_hdr'])]

        by_msme = defaultdict(list)
        for r in rpts:
            by_msme[r.msme].append(r)

        for msme, mrpts in sorted(by_msme.items(), key=lambda x: x[0].business_name):
            mrpts_s = sorted(mrpts, key=lambda r: r.visit_date or '')
            bge_block.append(Spacer(1, 4))
            bge_block.append(Paragraph(
                f'<b>{_safe_html(msme.business_name)}</b>'
                f'  ({len(mrpts_s)} visit{"s" if len(mrpts_s)!=1 else ""})',
                _s_msmeh,
            ))
            for r in mrpts_s:
                vt_lbl   = VISIT_LABELS_Q.get(r.visit_type, r.visit_type)
                date_str = str(r.visit_date) if r.visit_date else '—'
                parts = [
                    ('Support',     r.support_provided),
                    ('Achievement', r.key_achievement),
                    ('Challenges',  r.challenges_identified),
                    ('Action Plan', r.action_plan),
                ]
                bge_block.append(Paragraph(f'[{date_str} | {_safe_html(vt_lbl)}]', _s_vrh))
                has_text = False
                for fl, fv in parts:
                    if fv and fv.strip():
                        snippet = fv.strip()[:400] + ('…' if len(fv.strip()) > 400 else '')
                        bge_block.append(Paragraph(
                            f'<b>{_safe_html(fl)}:</b> {_safe_html(snippet)}',
                            _s_vrb,
                        ))
                        has_text = True
                if not has_text:
                    bge_block.append(Paragraph('(No narrative recorded)', _s_vrn))

        story.append(KeepTogether(bge_block[:4]))
        story.extend(bge_block[4:])

    story.append(Spacer(1, 12))
    story.append(HRFlowable(width='100%', thickness=0.8, color=NAVY2, spaceAfter=4))
    story.append(Paragraph(
        f'Generated from PRUDEV II Portfolio Management System  ·  Period: {period_str}',
        ParagraphStyle('foot2', fontName=FONT_REGULAR, fontSize=7.5,
                       textColor=HexColor('#888888'), alignment=TA_CENTER),
    ))

    doc.build(story, onFirstPage=_header, onLaterPages=_header)
    buf.seek(0)
    return buf


# ─────────────────────────────────────────────────────────────────────────────
# Programme Activity Report
# ─────────────────────────────────────────────────────────────────────────────

def render_activity_report(data_updates, sessions, mentor_reports,
                           start_date=None, end_date=None, label=''):
    """Generate a Programme Activity Report PDF.

    Args:
        data_updates:   QuerySet of MSMEReport (visit_type='data_update')
                        with select_related('bge', 'msme') already applied.
        sessions:       QuerySet of TrainingSession with prefetch_related applied.
        mentor_reports: QuerySet of MentorTrainingReport with select_related applied.
        start_date:     datetime.date or None (display only).
        end_date:       datetime.date or None (display only).
        label:          Optional period label string.

    Returns:
        io.BytesIO with the PDF bytes, seeked to 0.
    """
    import datetime as _dt
    from collections import defaultdict
    from reportlab.graphics.shapes import Drawing
    from reportlab.graphics.charts.barcharts import VerticalBarChart

    NAVY2   = HexColor('#162A3A')
    ACCENT2 = HexColor('#C0392B')
    GREEN   = HexColor('#2E7D32')
    AMBER   = HexColor('#E67E22')
    MID     = HexColor('#2B5278')

    sq = _qr_styles()

    # ── Materialise querysets once ────────────────────────────────────────────
    updates_list  = list(data_updates.select_related('bge', 'msme')
                         .order_by('visit_date'))
    sessions_list = list(sessions.prefetch_related('attendances', 'topic')
                         .order_by('date'))
    mentor_list   = list(mentor_reports.select_related('bge', 'session')
                         .order_by('session__date'))

    # KPI figures
    n_updates    = len(updates_list)
    n_sessions   = len(sessions_list)
    n_attendance = sum(
        s_obj.attendances.filter(present=True).count()
        for s_obj in sessions_list
    )
    n_mentor = len(mentor_list)

    dates_all = (
        [r.visit_date for r in updates_list if r.visit_date]
        + [s_obj.date for s_obj in sessions_list if s_obj.date]
        + [m.session.date for m in mentor_list if m.session and m.session.date]
    )
    period_str = label or (
        f'{min(dates_all)} to {max(dates_all)}' if dates_all else 'All dates'
    )

    # ── Monthly activity counts for chart ────────────────────────────────────
    month_data = defaultdict(lambda: [0, 0, 0])  # [data_updates, training, mentor]
    for r in updates_list:
        if r.visit_date:
            key = r.visit_date.strftime('%b %y')
            month_data[key][0] += 1
    for s_obj in sessions_list:
        if s_obj.date:
            key = s_obj.date.strftime('%b %y')
            month_data[key][1] += 1
    for m in mentor_list:
        if m.session and m.session.date:
            key = m.session.date.strftime('%b %y')
            month_data[key][2] += 1

    buf, doc = _build_doc()
    import reportlab.lib.pagesizes as _pgsizes
    PAGE_W = _pgsizes.A4[0]
    LM = RM = 20 * mm
    CW = PAGE_W - LM - RM
    story = []

    # ── Title block ───────────────────────────────────────────────────────────
    story.append(Spacer(1, 6))
    story.append(Paragraph('PRUDEV II — Programme Activity Report', sq['title']))
    story.append(Paragraph(f'Period: {period_str}', sq['sub']))
    story.append(Spacer(1, 6))
    story.append(HRFlowable(width='100%', thickness=1.5, color=ACCENT2, spaceAfter=6))

    # ── KPI strip ─────────────────────────────────────────────────────────────
    def _kpi_cell(num_txt, lbl_txt, idx):
        num_s = ParagraphStyle(f'akn{idx}', fontName=FONT_BOLD, fontSize=18,
                               textColor=HexColor('#FFFFFF'), alignment=TA_CENTER, leading=22)
        lbl_s = ParagraphStyle(f'akl{idx}', fontName=FONT_REGULAR, fontSize=7.5,
                               textColor=HexColor('#FFFFFF'), alignment=TA_CENTER)
        return [Paragraph(num_txt, num_s), Paragraph(lbl_txt, lbl_s)]

    kpi_t = Table([[
        _kpi_cell(str(n_updates),    'Data Update Visits',        0),
        _kpi_cell(str(n_sessions),   'Training Sessions',         1),
        _kpi_cell(str(n_attendance), 'Total Training Attendance', 2),
        _kpi_cell(str(n_mentor),     'Mentor Sessions',           3),
    ]], colWidths=[CW / 4] * 4)
    kpi_t.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (0, 0), ACCENT2),
        ('BACKGROUND', (1, 0), (1, 0), MID),
        ('BACKGROUND', (2, 0), (2, 0), GREEN),
        ('BACKGROUND', (3, 0), (3, 0), AMBER),
        ('TOPPADDING',    (0, 0), (-1, -1), 10),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 10),
        ('LEFTPADDING',   (0, 0), (-1, -1), 4),
        ('RIGHTPADDING',  (0, 0), (-1, -1), 4),
        ('VALIGN',  (0, 0), (-1, -1), 'MIDDLE'),
        ('ALIGN',   (0, 0), (-1, -1), 'CENTER'),
    ]))
    story.append(kpi_t)
    story.append(Spacer(1, 12))

    # ── Monthly bar chart ─────────────────────────────────────────────────────
    if month_data:
        sorted_months = sorted(
            month_data.keys(),
            key=lambda k: _dt.datetime.strptime(k, '%b %y'),
        )
        chart_w = float(CW)
        chart_h = 80.0
        d = Drawing(chart_w, chart_h + 20)
        bc = VerticalBarChart()
        bc.x = 30
        bc.y = 20
        bc.width  = chart_w - 40
        bc.height = chart_h
        bc.data = [
            [month_data[m][0] for m in sorted_months],
            [month_data[m][1] for m in sorted_months],
            [month_data[m][2] for m in sorted_months],
        ]
        bc.categoryAxis.categoryNames   = sorted_months
        bc.categoryAxis.labels.fontSize = 6
        bc.categoryAxis.labels.angle    = 30
        bc.categoryAxis.labels.boxAnchor = 'ne'
        bc.valueAxis.labels.fontSize    = 7
        bc.valueAxis.minimumTickSpacing = 1
        bc.valueAxis.rangeRound         = 'both'
        bc.bars[0].fillColor = HexColor('#C0392B')
        bc.bars[1].fillColor = HexColor('#2B5278')
        bc.bars[2].fillColor = HexColor('#E67E22')
        bc.groupSpacing = 4
        bc.barSpacing   = 1
        d.add(bc)

        story.append(Paragraph('Monthly Activity Overview', sq['h1']))
        story.append(HRFlowable(width='100%', thickness=0.8, color=ACCENT2, spaceAfter=4))
        leg_style = ParagraphStyle('ar_leg', fontName=FONT_REGULAR, fontSize=7.5,
                                   textColor=NAVY2)
        leg_t = Table([[
            [Paragraph('<font color="#C0392B">&#9632;</font> Data Updates', leg_style)],
            [Paragraph('<font color="#2B5278">&#9632;</font> Training Sessions', leg_style)],
            [Paragraph('<font color="#E67E22">&#9632;</font> Mentor Sessions', leg_style)],
        ]], colWidths=[CW / 3] * 3, hAlign='LEFT')
        leg_t.setStyle(TableStyle([
            ('VALIGN',        (0, 0), (-1, -1), 'MIDDLE'),
            ('TOPPADDING',    (0, 0), (-1, -1), 2),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 2),
        ]))
        story.append(leg_t)
        story.append(d)
        story.append(Spacer(1, 10))

    # ═════════════════════════════════════════════════════════════════════════
    # SECTION 1: Data Collection Visits
    # ═════════════════════════════════════════════════════════════════════════
    story.append(Paragraph('Section 1 — Data Collection Visits', sq['h1']))
    story.append(HRFlowable(width='100%', thickness=0.8, color=ACCENT2, spaceAfter=4))

    if not updates_list:
        story.append(Paragraph('No data-collection visits recorded for this period.', sq['body']))
    else:
        by_bge_u = defaultdict(list)
        for r in updates_list:
            by_bge_u[r.bge].append(r)

        u_rows = [[
            Paragraph('BGE Name',      sq['th']),
            Paragraph('MSMEs Visited', sq['th']),
            Paragraph('Visit Dates',   sq['th']),
            Paragraph('No. Visits',    sq['th']),
        ]]
        for bge_obj, rpts in sorted(by_bge_u.items(),
                                    key=lambda x: x[0].name if x[0] else ''):
            msmes_visited = ', '.join(sorted({
                r.msme.business_name for r in rpts if r.msme
            }))
            dates_str = ', '.join(sorted({
                str(r.visit_date) for r in rpts if r.visit_date
            }))
            bge_name = bge_obj.name if bge_obj else '—'
            u_rows.append([
                Paragraph(_safe_html(bge_name), sq['td']),
                Paragraph(_safe_html(msmes_visited or '—'), sq['td']),
                Paragraph(_safe_html(dates_str or '—'), sq['td']),
                Paragraph(str(len(rpts)), sq['tdc']),
            ])
        story.append(_qr_table(u_rows, [CW*0.22, CW*0.38, CW*0.28, CW*0.12]))

    story.append(Spacer(1, 12))

    # ═════════════════════════════════════════════════════════════════════════
    # SECTION 2: Training Sessions
    # ═════════════════════════════════════════════════════════════════════════
    story.append(Paragraph('Section 2 — Training Sessions', sq['h1']))
    story.append(HRFlowable(width='100%', thickness=0.8, color=ACCENT2, spaceAfter=4))

    if not sessions_list:
        story.append(Paragraph('No training sessions recorded for this period.', sq['body']))
    else:
        ts_rows = [[
            Paragraph('Date',     sq['th']),
            Paragraph('Title',    sq['th']),
            Paragraph('Location', sq['th']),
            Paragraph('Topic',    sq['th']),
            Paragraph('Total',    sq['th']),
            Paragraph('Male',     sq['th']),
            Paragraph('Female',   sq['th']),
        ]]
        total_m = total_f = total_youth_m = total_youth_f = 0
        total_refugee = total_host = 0
        for sess in sessions_list:
            atts = list(sess.attendances.filter(present=True))
            t_total = len(atts)
            t_male  = sum(1 for a in atts if a.gender == 'M')
            t_fem   = sum(1 for a in atts if a.gender == 'F')
            total_m += t_male
            total_f += t_fem
            total_youth_m   += sum(1 for a in atts if a.gender == 'M' and a.age_group == '18-34')
            total_youth_f   += sum(1 for a in atts if a.gender == 'F' and a.age_group == '18-34')
            total_refugee   += sum(1 for a in atts if a.refugee_status == 'R')
            total_host      += sum(1 for a in atts if a.refugee_status == 'H')
            topic_name = sess.topic.name if sess.topic else '—'
            ts_rows.append([
                Paragraph(str(sess.date), sq['tdc']),
                Paragraph(_safe_html(sess.title), sq['td']),
                Paragraph(_safe_html(sess.location or '—'), sq['td']),
                Paragraph(_safe_html(topic_name), sq['td']),
                Paragraph(str(t_total), sq['tdc']),
                Paragraph(str(t_male),  sq['tdc']),
                Paragraph(str(t_fem),   sq['tdc']),
            ])
        story.append(_qr_table(
            ts_rows,
            [CW*0.1, CW*0.25, CW*0.18, CW*0.18, CW*0.1, CW*0.095, CW*0.095],
        ))
        story.append(Spacer(1, 6))

        grand_total = total_m + total_f
        if grand_total:
            pct_m = int(100 * total_m / grand_total)
            pct_f = 100 - pct_m
            summary_txt = (
                f'Across {n_sessions} training session{"s" if n_sessions != 1 else ""}, '
                f'a total of <b>{grand_total}</b> participants attended '
                f'({total_m} male / {total_f} female — {pct_m}% / {pct_f}%). '
                f'Youth participants (18–34): <b>{total_youth_m + total_youth_f}</b> '
                f'({total_youth_m} male, {total_youth_f} female). '
                f'Refugee participants: <b>{total_refugee}</b>; '
                f'Host-community participants: <b>{total_host}</b>.'
            )
            story.append(Paragraph(summary_txt, sq['body']))

    story.append(Spacer(1, 12))

    # ═════════════════════════════════════════════════════════════════════════
    # SECTION 3: Mentorship Support
    # ═════════════════════════════════════════════════════════════════════════
    story.append(Paragraph('Section 3 — Mentorship Support', sq['h1']))
    story.append(HRFlowable(width='100%', thickness=0.8, color=ACCENT2, spaceAfter=4))

    if not mentor_list:
        story.append(Paragraph('No mentorship reports recorded for this period.', sq['body']))
    else:
        by_bge_m = defaultdict(list)
        for m in mentor_list:
            by_bge_m[m.bge].append(m)

        m_rows = [[
            Paragraph('Mentor BGE',      sq['th']),
            Paragraph('Sessions',        sq['th']),
            Paragraph('MSMEs Supported', sq['th']),
            Paragraph('Session Dates',   sq['th']),
        ]]
        for bge_obj, mrpts in sorted(by_bge_m.items(),
                                     key=lambda x: x[0].name if x[0] else ''):
            sess_dates = ', '.join(sorted({
                str(m.session.date)
                for m in mrpts if m.session and m.session.date
            }))
            msmes_parts = [
                m.msmes_mentored.strip()
                for m in mrpts if m.msmes_mentored and m.msmes_mentored.strip()
            ]
            msmes_combined = '; '.join(msmes_parts) if msmes_parts else '—'
            bge_name = bge_obj.name if bge_obj else '—'
            m_rows.append([
                Paragraph(_safe_html(bge_name), sq['td']),
                Paragraph(str(len(mrpts)), sq['tdc']),
                Paragraph(_safe_html(msmes_combined[:300]), sq['td']),
                Paragraph(_safe_html(sess_dates or '—'), sq['td']),
            ])
        story.append(_qr_table(m_rows, [CW*0.25, CW*0.1, CW*0.38, CW*0.27]))

    story.append(Spacer(1, 12))
    story.append(HRFlowable(width='100%', thickness=0.8, color=NAVY2, spaceAfter=4))
    story.append(Paragraph(
        f'Generated from PRUDEV II Portfolio Management System  ·  Period: {period_str}',
        ParagraphStyle('ar_foot', fontName=FONT_REGULAR, fontSize=7.5,
                       textColor=HexColor('#888888'), alignment=TA_CENTER),
    ))

    doc.build(story, onFirstPage=_header, onLaterPages=_header)
    buf.seek(0)
    return buf


def generate_enterprise_improvement_plan_pdf(plan):
    """
    Generate the official PRUDEV II MSME Business Assessment & Technical Business Improvement Plan (TBIP) PDF.
    """
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=14 * mm,
        rightMargin=14 * mm,
        topMargin=28 * mm,
        bottomMargin=18 * mm,
    )

    s = _styles()
    CW = doc.width  # available printable width

    from .views.enterprise_improvement_plan import TBIP_CATEGORIES, calculate_diagnostic

    answers = plan.assessment_answers or {}
    gap_notes = plan.gap_notes or {}
    diag = plan.diagnostic_snapshot or calculate_diagnostic(answers)
    categories_diag = diag.get('categories', {})
    ov_priority = plan.overall_priority or diag.get('overall_priority', 'Low')

    # Custom styles
    p_title = ParagraphStyle(
        'tbip_title',
        parent=s['h1'],
        fontSize=15,
        leading=18,
        textColor=HexColor('#9E0A1E'),
        fontName=FONT_BOLD,
        spaceAfter=2,
    )
    p_sub = ParagraphStyle(
        'tbip_sub',
        parent=s['body'],
        fontSize=8.5,
        leading=11,
        textColor=HexColor('#555555'),
        spaceAfter=8,
    )
    p_sec_hdr = ParagraphStyle(
        'tbip_sec',
        fontName=FONT_BOLD,
        fontSize=10.5,
        leading=13,
        textColor=HexColor('#1A365D'),
        spaceBefore=10,
        spaceAfter=4,
    )
    th_style = ParagraphStyle(
        'tbip_th',
        fontName=FONT_BOLD,
        fontSize=8,
        leading=10,
        textColor=HexColor('#FFFFFF'),
        alignment=TA_LEFT,
    )
    th_style_c = ParagraphStyle(
        'tbip_th_c',
        parent=th_style,
        alignment=TA_CENTER,
    )
    td_style = ParagraphStyle(
        'tbip_td',
        fontName=FONT_REGULAR,
        fontSize=7.5,
        leading=9.5,
        textColor=HexColor('#222222'),
    )
    td_bold = ParagraphStyle(
        'tbip_td_b',
        parent=td_style,
        fontName=FONT_BOLD,
        textColor=HexColor('#1A2F4B'),
    )
    td_style_c = ParagraphStyle(
        'tbip_td_c',
        parent=td_style,
        alignment=TA_CENTER,
    )

    story = []

    # Title & Subtitle
    story.append(Paragraph("PRUDEV II — MSME Business Assessment & Technical Business Improvement Plan", p_title))
    story.append(Paragraph("Enterprise Diagnostic Assessment and Actionable Technical Improvement Roadmap", p_sub))

    # Meta card table
    meta_data = [
        [
            Paragraph("<b>MSME Name:</b>", td_style),
            Paragraph(_safe_html(plan.msme.name), td_bold),
            Paragraph("<b>Assessment Date:</b>", td_style),
            Paragraph(str(plan.assessment_date), td_bold),
        ],
        [
            Paragraph("<b>MSME Code:</b>", td_style),
            Paragraph(_safe_html(plan.msme.msme_code or '—'), td_style),
            Paragraph("<b>Lead BGE:</b>", td_style),
            Paragraph(_safe_html(plan.bge.name if plan.bge else '—'), td_style),
        ],
        [
            Paragraph("<b>District / Sector:</b>", td_style),
            Paragraph(_safe_html(f"{plan.msme.district or '—'} · {plan.msme.sector or '—'}"), td_style),
            Paragraph("<b>Overall Priority / Status:</b>", td_style),
            Paragraph(f"<b>{ov_priority} Priority</b> · {plan.get_status_display()}", td_bold),
        ],
    ]
    meta_table = Table(meta_data, colWidths=[CW * 0.20, CW * 0.30, CW * 0.22, CW * 0.28])
    meta_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), HexColor('#F8FAFC')),
        ('BOX', (0, 0), (-1, -1), 0.75, HexColor('#CBD5E1')),
        ('INNERGRID', (0, 0), (-1, -1), 0.5, HexColor('#E2E8F0')),
        ('TOPPADDING', (0, 0), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
        ('LEFTPADDING', (0, 0), (-1, -1), 6),
        ('RIGHTPADDING', (0, 0), (-1, -1), 6),
    ]))
    story.append(meta_table)
    story.append(Spacer(1, 8))

    # Section 1: Diagnostic Snapshot Table
    story.append(Paragraph("1. Diagnostic Snapshot — Category Status & Capacity Scores", p_sec_hdr))
    snap_rows = [[
        Paragraph("Category", th_style),
        Paragraph("Status", th_style_c),
        Paragraph("Score / Readiness", th_style_c),
        Paragraph("Gaps (Missing / Needs Imp)", th_style_c),
        Paragraph("BGE Diagnostic Note", th_style),
    ]]

    for cat in TBIP_CATEGORIES:
        cat_name = cat['name']
        cdata = categories_diag.get(cat_name, {})
        c_status = cdata.get('status', 'Not Assessed')
        score_pct = cdata.get('score_pct', 0.0)
        c_ratio = cdata.get('ratio', f"{cdata.get('not_available', 0)} missing · {cdata.get('needs_improvement', 0)} needs imp")
        note = gap_notes.get(cat_name) or gap_notes.get(cat['id']) or '—'

        snap_rows.append([
            Paragraph(_safe_html(cat_name), td_bold),
            Paragraph(_safe_html(c_status), td_style_c),
            Paragraph(f"<b>{score_pct}%</b>", td_style_c),
            Paragraph(_safe_html(c_ratio), td_style_c),
            Paragraph(_safe_html(note), td_style),
        ])

    snap_table = Table(snap_rows, colWidths=[CW * 0.25, CW * 0.16, CW * 0.14, CW * 0.20, CW * 0.25])
    snap_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), HexColor('#2A4365')),
        ('TEXTCOLOR', (0, 0), (-1, 0), HexColor('#FFFFFF')),
        ('GRID', (0, 0), (-1, -1), 0.5, HexColor('#CBD5E1')),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [HexColor('#FFFFFF'), HexColor('#F8FAFC')]),
        ('TOPPADDING', (0, 0), (-1, -1), 3.5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 3.5),
        ('LEFTPADDING', (0, 0), (-1, -1), 5),
        ('RIGHTPADDING', (0, 0), (-1, -1), 5),
    ]))
    story.append(snap_table)
    story.append(Spacer(1, 8))

    # Section 2: MSME Targeted BDS Support & Capacity Needs
    help_areas = plan.help_needed_areas or []
    help_desc = plan.help_needed_description or ''
    if help_areas or help_desc:
        story.append(Paragraph("2. Targeted Areas Where MSME Needs BDS Support", p_sec_hdr))
        areas_text = " · ".join([f"<b>• {a}</b>" for a in help_areas]) if help_areas else "None specifically checked."
        help_data = [
            [
                Paragraph("<b>Priority Help Areas:</b>", td_style),
                Paragraph(_safe_html(areas_text), td_style),
            ],
            [
                Paragraph("<b>Specific Technical Assistance Needs:</b>", td_style),
                Paragraph(_safe_html(help_desc or "—"), td_style),
            ],
        ]
        help_table = Table(help_data, colWidths=[CW * 0.25, CW * 0.75])
        help_table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, -1), HexColor('#F8FAFC')),
            ('BOX', (0, 0), (-1, -1), 0.75, HexColor('#CBD5E1')),
            ('INNERGRID', (0, 0), (-1, -1), 0.5, HexColor('#E2E8F0')),
            ('TOPPADDING', (0, 0), (-1, -1), 4),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
            ('LEFTPADDING', (0, 0), (-1, -1), 6),
            ('RIGHTPADDING', (0, 0), (-1, -1), 6),
        ]))
        story.append(help_table)
        story.append(Spacer(1, 8))

    # Section 3: Priority Actions Table (TBIP)
    sec_num = "3" if (help_areas or help_desc) else "2"
    story.append(Paragraph(f"{sec_num}. Priority Actions — Technical Business Improvement Plan (Roadmap)", p_sec_hdr))
    act_rows = [[
        Paragraph("Rank / Priority", th_style_c),
        Paragraph("Priority Action", th_style),
        Paragraph("Category", th_style),
        Paragraph("BGE Days", th_style_c),
        Paragraph("Means of Verification", th_style),
        Paragraph("Owner / Timeline", th_style),
        Paragraph("Status", th_style_c),
    ]]

    actions_list = plan.priority_actions or []
    if not actions_list:
        actions_list = [{'id': 1, 'ranking': 1, 'priority_level': 'High', 'action': 'No priority actions recorded yet.', 'category': '—', 'bge_support_days': '—', 'means_of_verification': '—', 'owner': '—', 'timeline': '—', 'outcome': '—', 'status': 'Pending'}]

    for idx, act in enumerate(actions_list):
        ranking_val = act.get('ranking') or idx + 1
        p_level = act.get('priority_level') or act.get('priority') or 'High'
        bge_days = act.get('bge_support_days') or act.get('support_days') or '—'
        mov = act.get('means_of_verification') or act.get('verification') or '—'
        owner_timeline = f"{act.get('owner', 'BGE')} · {act.get('timeline', '30 days')}"

        act_rows.append([
            Paragraph(f"<b>#{ranking_val}</b><br/>{p_level}", td_style_c),
            Paragraph(_safe_html(act.get('action', act.get('priority_action', '—'))), td_style),
            Paragraph(_safe_html(act.get('category', act.get('linked_category', '—'))), td_style),
            Paragraph(f"<b>{bge_days}</b>", td_style_c),
            Paragraph(_safe_html(mov), td_style),
            Paragraph(_safe_html(owner_timeline), td_style),
            Paragraph(_safe_html(act.get('status', 'Pending')), td_style_c),
        ])

    act_table = Table(act_rows, colWidths=[CW * 0.10, CW * 0.28, CW * 0.16, CW * 0.08, CW * 0.18, CW * 0.12, CW * 0.08])
    act_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), HexColor('#1A365D')),
        ('TEXTCOLOR', (0, 0), (-1, 0), HexColor('#FFFFFF')),
        ('GRID', (0, 0), (-1, -1), 0.5, HexColor('#CBD5E1')),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [HexColor('#FFFFFF'), HexColor('#F8FAFC')]),
        ('TOPPADDING', (0, 0), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
        ('LEFTPADDING', (0, 0), (-1, -1), 4),
        ('RIGHTPADDING', (0, 0), (-1, -1), 4),
    ]))
    story.append(act_table)
    story.append(Spacer(1, 10))

    # Section 3: Sign-off & Approvals
    sig_data = [
        [
            Paragraph("<b>BGE Sign-off:</b>", td_style),
            Paragraph(_safe_html(plan.bge_sign_off_name or (plan.bge.name if plan.bge_signed else '—')), td_bold),
            Paragraph("<b>Date:</b>", td_style),
            Paragraph(str(plan.bge_signed_at or '—'), td_style),
        ],
        [
            Paragraph("<b>Head of Assignment Approval:</b>", td_style),
            Paragraph(_safe_html(plan.hoa_sign_off_name or (plan.hoa_approved_by.get_full_name() if plan.hoa_approved_by else '—')), td_bold),
            Paragraph("<b>Date:</b>", td_style),
            Paragraph(str(plan.hoa_approved_at or '—'), td_style),
        ],
    ]
    if plan.hoa_notes:
        sig_data.append([
            Paragraph("<b>Approval Notes:</b>", td_style),
            Paragraph(_safe_html(plan.hoa_notes), td_style),
            Paragraph("", td_style),
            Paragraph("", td_style),
        ])

    sig_table = Table(sig_data, colWidths=[CW * 0.28, CW * 0.38, CW * 0.10, CW * 0.24])
    sig_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), HexColor('#F1F5F9')),
        ('BOX', (0, 0), (-1, -1), 0.75, HexColor('#94A3B8')),
        ('INNERGRID', (0, 0), (-1, -1), 0.5, HexColor('#E2E8F0')),
        ('TOPPADDING', (0, 0), (-1, -1), 5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
        ('LEFTPADDING', (0, 0), (-1, -1), 6),
        ('RIGHTPADDING', (0, 0), (-1, -1), 6),
    ]))
    story.append(KeepTogether([sig_table]))

    story.append(Spacer(1, 10))
    story.append(HRFlowable(width='100%', thickness=0.8, color=HexColor('#CBD5E1'), spaceAfter=4))
    story.append(Paragraph(
        f"Generated from PRUDEV II Portfolio Management System · Assessment Date: {plan.assessment_date}",
        ParagraphStyle('tbip_foot', fontName=FONT_REGULAR, fontSize=7, textColor=HexColor('#888888'), alignment=TA_CENTER),
    ))

    doc.build(story, onFirstPage=_header, onLaterPages=_header)
    buf.seek(0)
    return buf.getvalue()


def generate_financial_improvement_plan_pdf(plan):
    """
    Generate the official PRUDEV II MSME Financial Improvement Action Plan (FIAP) PDF.
    Access to Finance, Credit Readiness & Financial Institution Linkage.
    """
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=14 * mm,
        rightMargin=14 * mm,
        topMargin=26 * mm,
        bottomMargin=16 * mm,
    )

    s = _styles()
    CW = doc.width

    p_title = ParagraphStyle(
        'fiap_title',
        parent=s['h1'],
        fontSize=14,
        leading=17,
        textColor=HexColor('#9E0A1E'),
        fontName=FONT_BOLD,
        spaceAfter=2,
    )
    p_sub = ParagraphStyle(
        'fiap_sub',
        parent=s['body'],
        fontSize=8.5,
        leading=11,
        textColor=HexColor('#555555'),
        spaceAfter=6,
    )
    p_sec_hdr = ParagraphStyle(
        'fiap_sec_hdr',
        parent=s['h2'],
        fontSize=10,
        leading=13,
        textColor=HexColor('#9E0A1E'),
        fontName=FONT_BOLD,
        spaceBefore=6,
        spaceAfter=4,
    )
    td_style = ParagraphStyle('fiap_td', fontName=FONT_REGULAR, fontSize=8, leading=10.5, textColor=HexColor('#1E293B'))
    td_bold = ParagraphStyle('fiap_td_bold', fontName=FONT_BOLD, fontSize=8, leading=10.5, textColor=HexColor('#0F172A'))
    td_muted = ParagraphStyle('fiap_td_muted', fontName=FONT_REGULAR, fontSize=7.5, leading=9.5, textColor=HexColor('#64748B'))

    story = []

    # Title Banner
    story.append(Paragraph("PRUDEV II — Promoting Rural Development II", p_title))
    story.append(Paragraph("<b>MSME FINANCIAL IMPROVEMENT ACTION PLAN — ACCESS TO FINANCE</b><br/>"
                           "Diagnostic Categorization, Phased Credit-Readiness Roadmap & FSP Linkage", p_sub))
    story.append(HRFlowable(width='100%', thickness=1.5, color=HexColor('#9E0A1E'), spaceAfter=6))

    # Priority styling
    p_level = (plan.support_priority or 'Medium').capitalize()
    p_colors = {
        'High': ('#FEF2F2', '#DC2626', '#991B1B'),
        'Medium': ('#FFFBEB', '#D97706', '#92400E'),
        'Low': ('#F0FDF4', '#16A34A', '#166534'),
    }
    bg_p, border_p, text_p = p_colors.get(p_level, ('#F1F5F9', '#64748B', '#334155'))

    # Metadata Table
    m = plan.msme
    loc_str = m.address or m.district or '—'
    bge_str = f"{plan.bge.name} ({plan.bge.bge_code or '—'})" if plan.bge else "—"
    
    meta_data = [
        [
            Paragraph("<b>Enterprise Name:</b>", td_style),
            Paragraph(f"<b>{_safe_html(m.business_name)}</b>", td_bold),
            Paragraph("<b>MSME Code:</b>", td_style),
            Paragraph(_safe_html(m.msme_code or '—'), td_style),
        ],
        [
            Paragraph("<b>Business Sector:</b>", td_style),
            Paragraph(_safe_html(m.sector or '—'), td_style),
            Paragraph("<b>Assessment Date:</b>", td_style),
            Paragraph(str(plan.assessment_date or '—'), td_style),
        ],
        [
            Paragraph("<b>Enterprise Owner:</b>", td_style),
            Paragraph(_safe_html(f"{m.owner_name or '—'} ({m.phone or '—'})"), td_style),
            Paragraph("<b>Support Priority:</b>", td_style),
            Paragraph(f"<font color='{text_p}'><b>{p_level} Priority</b></font>", td_bold),
        ],
        [
            Paragraph("<b>Location:</b>", td_style),
            Paragraph(_safe_html(loc_str), td_style),
            Paragraph("<b>Assigned BGE:</b>", td_style),
            Paragraph(_safe_html(bge_str), td_style),
        ],
    ]

    meta_table = Table(meta_data, colWidths=[CW * 0.20, CW * 0.35, CW * 0.20, CW * 0.25])
    meta_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), HexColor('#F8FAFC')),
        ('BOX', (0, 0), (-1, -1), 0.75, HexColor('#CBD5E1')),
        ('INNERGRID', (0, 0), (-1, -1), 0.5, HexColor('#E2E8F0')),
        ('TOPPADDING', (0, 0), (-1, -1), 3.5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 3.5),
        ('LEFTPADDING', (0, 0), (-1, -1), 5),
        ('RIGHTPADDING', (0, 0), (-1, -1), 5),
    ]))
    story.append(meta_table)
    story.append(Spacer(1, 6))

    # Section 1: Primary Action Plan Category
    story.append(Paragraph("1. PRIMARY ACTION PLAN CATEGORY (Most Binding Barrier to Finance)", p_sec_hdr))
    cat_desc = plan.category_addresses or ''
    if not cat_desc:
        from .fiap_constants import FIAP_CATEGORIES
        c_match = next((c for c in FIAP_CATEGORIES if c['id'] == plan.category), None)
        if c_match:
            cat_desc = c_match['what_it_addresses']

    cat_data = [
        [
            Paragraph(f"<b>Primary Category:</b> {_safe_html(plan.get_category_display())}", td_bold),
        ],
        [
            Paragraph(f"<b>What It Addresses:</b> {_safe_html(cat_desc)}", td_style),
        ],
    ]
    sec_cats = getattr(plan, 'secondary_categories', None) or []
    if sec_cats:
        from .fiap_constants import FIAP_CATEGORIES
        cat_map = {c['id']: f"{c['number']}. {c['name']}" for c in FIAP_CATEGORIES}
        sec_names = [cat_map.get(sid, sid) for sid in sec_cats]
        if sec_names:
            cat_data.append([
                Paragraph(f"<b>Additional Action Point Areas:</b> {_safe_html(' • '.join(sec_names))}", td_style)
            ])
    cat_table = Table(cat_data, colWidths=[CW])
    cat_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), HexColor('#EFF6FF')),
        ('BOX', (0, 0), (-1, -1), 0.75, HexColor('#93C5FD')),
        ('TOPPADDING', (0, 0), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
        ('LEFTPADDING', (0, 0), (-1, -1), 6),
        ('RIGHTPADDING', (0, 0), (-1, -1), 6),
    ]))
    story.append(cat_table)
    story.append(Spacer(1, 6))

    # Section 2: Diagnostic Gaps Identified
    story.append(Paragraph("2. DIAGNOSTIC GAPS IDENTIFIED", p_sec_hdr))
    gaps = plan.gaps_identified or []
    gap_paragraphs = []
    if gaps:
        for g in gaps:
            gap_paragraphs.append(Paragraph(f"• {_safe_html(str(g))}", td_style))
    else:
        gap_paragraphs.append(Paragraph("<i>No specific gaps logged.</i>", td_muted))

    # Arrange gaps in two columns
    half = (len(gap_paragraphs) + 1) // 2
    col1 = gap_paragraphs[:half]
    col2 = gap_paragraphs[half:]
    while len(col2) < len(col1):
        col2.append(Paragraph("", td_style))

    gap_rows = []
    for c1, c2 in zip(col1, col2):
        gap_rows.append([c1, c2])

    gap_table = Table(gap_rows, colWidths=[CW * 0.5, CW * 0.5])
    gap_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), HexColor('#F8FAFC')),
        ('BOX', (0, 0), (-1, -1), 0.75, HexColor('#CBD5E1')),
        ('INNERGRID', (0, 0), (-1, -1), 0.25, HexColor('#E2E8F0')),
        ('TOPPADDING', (0, 0), (-1, -1), 3),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
        ('LEFTPADDING', (0, 0), (-1, -1), 6),
        ('RIGHTPADDING', (0, 0), (-1, -1), 6),
    ]))
    story.append(gap_table)

    if plan.gap_notes:
        story.append(Spacer(1, 3))
        story.append(Paragraph(f"<b>Diagnostic Notes:</b> {_safe_html(plan.gap_notes)}", td_style))

    story.append(Spacer(1, 6))

    # Section 3: Sequenced Phased Action Plan
    story.append(Paragraph("3. SEQUENCED FINANCIAL IMPROVEMENT ACTION PLAN (The Roadmap)", p_sec_hdr))
    steps = plan.action_plan_steps or []
    
    act_data = [
        [
            Paragraph("<b>#</b>", td_bold),
            Paragraph("<b>Action Plan Step Description</b>", td_bold),
            Paragraph("<b>Timeline</b>", td_bold),
            Paragraph("<b>Responsible</b>", td_bold),
            Paragraph("<b>Means of Verification</b>", td_bold),
        ]
    ]

    for idx, s_item in enumerate(steps):
        num = s_item.get('step', idx + 1)
        action_text = s_item.get('action', '')
        step_area = s_item.get('area') or s_item.get('category') or ''
        timeline = s_item.get('timeline', '')
        resp = s_item.get('responsible', 'Owner & BGE')
        verif = s_item.get('verification', 'Verified by BGE')
        
        step_desc_html = f"<font color='#1D4ED8'><b>[{_safe_html(step_area)}]</b></font><br/>{_safe_html(action_text)}" if step_area else _safe_html(action_text)
        act_data.append([
            Paragraph(str(num), td_style),
            Paragraph(step_desc_html, td_style),
            Paragraph(f"<b>{_safe_html(timeline)}</b>", td_style),
            Paragraph(_safe_html(resp), td_muted),
            Paragraph(_safe_html(verif), td_muted),
        ])

    act_table = Table(act_data, colWidths=[CW * 0.05, CW * 0.45, CW * 0.15, CW * 0.15, CW * 0.20])
    act_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), HexColor('#9E0A1E')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('BOX', (0, 0), (-1, -1), 0.75, HexColor('#9E0A1E')),
        ('INNERGRID', (0, 0), (-1, -1), 0.5, HexColor('#CBD5E1')),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, HexColor('#F8FAFC')]),
        ('TOPPADDING', (0, 0), (-1, -1), 3.5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 3.5),
        ('LEFTPADDING', (0, 0), (-1, -1), 4),
        ('RIGHTPADDING', (0, 0), (-1, -1), 4),
    ]))
    # For header text color in table
    for i in range(5):
        act_table.setStyle(TableStyle([('TEXTCOLOR', (i, 0), (i, 0), colors.white)]))
    story.append(act_table)
    story.append(Spacer(1, 6))

    # Section 4: Financing Target & Institutional Linkage
    story.append(Paragraph("4. FINANCING TARGET & INSTITUTIONAL LINKAGE", p_sec_hdr))
    fin_data = [
        [
            Paragraph("<b>Target Facility:</b>", td_style),
            Paragraph(_safe_html(plan.financing_target or 'Working Capital / Asset Loan'), td_bold),
            Paragraph("<b>Preferred FSP:</b>", td_style),
            Paragraph(_safe_html(plan.preferred_fsp or 'Centenary Bank'), td_bold),
        ],
        [
            Paragraph("<b>Target Amount:</b>", td_style),
            Paragraph(_safe_html(plan.estimated_amount or 'To be determined from cash flow'), td_style),
            Paragraph("<b>Current FSP in Use:</b>", td_style),
            Paragraph(_safe_html(plan.current_fsp or 'Mobile Money / Informal'), td_style),
        ],
        [
            Paragraph("<b>Active Loan Status:</b>", td_style),
            Paragraph("Active loan — Repayment protection priority" if plan.has_active_loan else "No active commercial loan", td_style),
            Paragraph("<b>Data Source:</b>", td_style),
            Paragraph(_safe_html(plan.data_source or 'Field Diagnostic & Mentorship'), td_muted),
        ],
    ]
    fin_table = Table(fin_data, colWidths=[CW * 0.22, CW * 0.33, CW * 0.20, CW * 0.25])
    fin_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), HexColor('#F1F5F9')),
        ('BOX', (0, 0), (-1, -1), 0.75, HexColor('#94A3B8')),
        ('INNERGRID', (0, 0), (-1, -1), 0.5, HexColor('#E2E8F0')),
        ('TOPPADDING', (0, 0), (-1, -1), 3.5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 3.5),
        ('LEFTPADDING', (0, 0), (-1, -1), 5),
        ('RIGHTPADDING', (0, 0), (-1, -1), 5),
    ]))
    story.append(fin_table)
    story.append(Spacer(1, 6))

    # Section 5: Commitments & Sign-off
    story.append(Paragraph("5. COMMITMENTS & VERIFICATION SIGN-OFF", p_sec_hdr))
    sig_data = [
        [
            Paragraph("<b>Enterprise Owner Commitment:</b><br/>"
                      "<i>I commit to implementing the record-keeping and operational changes specified in this plan.</i>", td_style),
            Paragraph(f"<b>Name:</b> {_safe_html(plan.owner_name or m.owner_name or '—')}<br/>"
                      f"<b>Status:</b> {'Committed & Signed' if plan.owner_committed else 'Pending Sign-off'}", td_style),
        ],
        [
            Paragraph("<b>BGE Mentor Declaration:</b><br/>"
                      "<i>I certify that I conducted this diagnostic, co-designed this roadmap, and will verify progress.</i>", td_style),
            Paragraph(f"<b>BGE Name:</b> {_safe_html(plan.bge_signature_name or plan.bge.name)} ({plan.bge.bge_code or '—'})<br/>"
                      f"<b>Verified Date:</b> {plan.bge_signed_at or plan.assessment_date}", td_style),
        ],
    ]
    sig_table = Table(sig_data, colWidths=[CW * 0.6, CW * 0.4])
    sig_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), HexColor('#F8FAFC')),
        ('BOX', (0, 0), (-1, -1), 0.75, HexColor('#94A3B8')),
        ('INNERGRID', (0, 0), (-1, -1), 0.5, HexColor('#E2E8F0')),
        ('TOPPADDING', (0, 0), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
        ('LEFTPADDING', (0, 0), (-1, -1), 6),
        ('RIGHTPADDING', (0, 0), (-1, -1), 6),
    ]))
    story.append(KeepTogether([sig_table]))

    story.append(Spacer(1, 8))
    story.append(HRFlowable(width='100%', thickness=0.8, color=HexColor('#CBD5E1'), spaceAfter=4))
    story.append(Paragraph(
        f"Generated from PRUDEV II Portfolio Management System · Assessment Date: {plan.assessment_date} · Status: {plan.get_status_display()}",
        ParagraphStyle('fiap_foot', fontName=FONT_REGULAR, fontSize=7, textColor=HexColor('#888888'), alignment=TA_CENTER),
    ))

    doc.build(story, onFirstPage=_header, onLaterPages=_header)
    buf.seek(0)
    return buf.getvalue()


def verify_pdf_printer_safe(pdf_data):
    """
    Automated check verifying that a generated PDF is 100% printer-safe:
    1. pdffonts: Every font must have 'yes' in the 'emb' column (fully embedded).
    2. pdfimages -list: Must contain NO 'smask' rows (no soft masks / transparency).
    3. qpdf --check: Must report no errors (clean PDF stream structure).
    Raises AssertionError if any check fails.
    """
    if hasattr(pdf_data, 'getvalue'):
        raw_bytes = pdf_data.getvalue()
    elif hasattr(pdf_data, 'read'):
        pdf_data.seek(0)
        raw_bytes = pdf_data.read()
    else:
        raw_bytes = bytes(pdf_data)

    with tempfile.NamedTemporaryFile(suffix='.pdf', delete=False) as tf:
        tf.write(raw_bytes)
        tf_path = tf.name

    try:
        # 1. Check embedded fonts via pdffonts
        try:
            res_fonts = subprocess.run(
                ['pdffonts', tf_path],
                capture_output=True, text=True, check=True
            )
            lines = res_fonts.stdout.strip().splitlines()
            if len(lines) > 2:
                for line in lines[2:]:
                    parts = line.split()
                    if len(parts) >= 5:
                        emb = parts[-4]
                        if emb.lower() != 'yes':
                            raise AssertionError(f"PDF contains non-embedded font: {line}")
        except FileNotFoundError:
            logger.warning("pdffonts CLI not found on PATH; skipping pdffonts check")

        # 2. Check no soft masks (smask) via pdfimages -list
        try:
            res_images = subprocess.run(
                ['pdfimages', '-list', tf_path],
                capture_output=True, text=True, check=True
            )
            for line in res_images.stdout.splitlines():
                if 'smask' in line.lower():
                    raise AssertionError(f"PDF contains transparency smask: {line}")
        except FileNotFoundError:
            logger.warning("pdfimages CLI not found on PATH; skipping pdfimages check")

        # 3. Check qpdf
        try:
            res_qpdf = subprocess.run(
                ['qpdf', '--check', tf_path],
                capture_output=True, text=True
            )
            if res_qpdf.returncode != 0:
                raise AssertionError(f"qpdf check failed: {res_qpdf.stderr or res_qpdf.stdout}")
        except FileNotFoundError:
            logger.warning("qpdf CLI not found on PATH; skipping qpdf check")

        return True
    finally:
        if os.path.exists(tf_path):
            os.remove(tf_path)




import hashlib
import json
from decimal import Decimal

from flask import flash, redirect, render_template, request, url_for

from vat_review_finalisation import (
    export_finalised_vat_review, export_vat_preparation_pack, load_finalisation, review_rows
)
from secrets import compare_digest, token_urlsafe


def snapshot_payload(company_id, start, end, schedules, worksheet):
    payload = json.dumps(
        {'company_id': company_id, 'period_start': start, 'period_end': end,
         'schedules': schedules, 'worksheet': worksheet},
        default=str, sort_keys=True, separators=(',', ':')
    )
    return payload, hashlib.sha256(payload.encode('utf-8')).hexdigest()


def decode_snapshot(payload):
    snapshot = json.loads(payload)
    for schedule in snapshot['schedules'].values():
        for key in ('document_total', 'other_total'):
            schedule[key] = Decimal(schedule[key])
        for row in schedule['documents'] + schedule['other']:
            row['amount'] = Decimal(row['amount'])
    worksheet = snapshot['worksheet']
    for key in ('input_vat', 'output_vat', 'document_difference'):
        if worksheet[key] is not None:
            worksheet[key] = Decimal(worksheet[key])
    return snapshot['schedules'], worksheet


def render_saved_draft(cursor, company, draft_id):
    cursor.execute(
        """
        SELECT draft_id, period_start, period_end, created_at, snapshot
        FROM vat_review_drafts WHERE company_id = %s AND draft_id = %s
        """,
        (company['company_id'], draft_id)
    )
    saved = cursor.fetchone()
    if not saved:
        flash('Saved VAT draft not found for this company.', 'error')
        return redirect(url_for('vat201_review'))
    schedules, worksheet = decode_snapshot(saved['snapshot'])
    finalisation = load_finalisation(cursor, company['company_id'], draft_id)
    export = request.args.get('export')
    if export in {'csv', 'pack'}:
        if not finalisation:
            flash('Finalise the review before downloading it.', 'error')
            return redirect(url_for('vat201_review', draft_id=draft_id))
        exporter = export_vat_preparation_pack if export == 'pack' else export_finalised_vat_review
        return exporter(company, saved, finalisation, schedules, worksheet)
    flagged = review_rows(schedules)
    if finalisation:
        for row, note in zip(flagged, finalisation['notes']):
            row['exclusion_reason'] = note['reason']
    return render_template(
        'vat_schedules.html', company=company, schedules=schedules, worksheet=worksheet,
        date_from=saved['period_start'], date_to=saved['period_end'], saved=saved,
        drafts=load_drafts(cursor, company['company_id']),
        finalisation=finalisation, flagged=flagged
    )


def load_drafts(cursor, company_id):
    cursor.execute(
        """
        SELECT draft_id, period_start, period_end, created_at
        FROM vat_review_drafts WHERE company_id = %s ORDER BY draft_id DESC
        """,
        (company_id,)
    )
    return cursor.fetchall()


def prepare_draft_save(request, session):
    if request.method != 'POST':
        session.setdefault('vat_draft_csrf', token_urlsafe(32))
        return True
    expected = session.get('vat_draft_csrf', '')
    token = request.form.get('csrf_token', '')
    return bool(expected and compare_digest(expected.encode(), token.encode()))


def save_draft(connection, cursor, company_id, user_id, start, end,
               schedules, worksheet, displayed_hash):
    payload, snapshot_hash = snapshot_payload(company_id, start, end, schedules, worksheet)
    live_url = url_for('vat201_review', date_from=start, date_to=end)
    if worksheet['document_difference'] is None:
        flash('Resolve the worksheet warnings that prevent saving.', 'error')
        return redirect(live_url)
    if not compare_digest(displayed_hash.encode(), snapshot_hash.encode()):
        flash('The worksheet changed. Review the updated figures before saving.', 'error')
        return redirect(live_url)

    cursor.execute(
        'SELECT draft_id FROM vat_review_drafts WHERE company_id = %s AND snapshot_hash = %s',
        (company_id, snapshot_hash)
    )
    existing = cursor.fetchone()
    if existing:
        flash('This version was already saved. The existing draft is open.', 'success')
        return redirect(url_for('vat201_review', draft_id=existing['draft_id']))

    cursor.execute(
        """
        INSERT INTO vat_review_drafts (
            company_id, period_start, period_end, snapshot_hash, snapshot, created_by_user_id
        ) VALUES (%s, %s, %s, %s, %s, %s)
        """,
        (company_id, start, end, snapshot_hash, payload, user_id)
    )
    draft_id = cursor.lastrowid
    cursor.execute(
        """
        INSERT INTO audit_logs (user_id, company_id, action, description)
        VALUES (%s, %s, %s, %s)
        """,
        (user_id, company_id, 'vat_review_draft_saved',
         f'VAT review draft {draft_id} for {start} to {end}.')
    )
    connection.commit()
    flash('VAT review draft saved.', 'success')
    return redirect(url_for('vat201_review', draft_id=draft_id))

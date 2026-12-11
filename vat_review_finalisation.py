import csv
import io
import json
from zipfile import ZIP_DEFLATED, ZipFile
from secrets import compare_digest

from flask import Response, flash, redirect, url_for


def review_rows(schedules):
    return [row for code in ('1300', '2100') for row in schedules[code]['other']]


def load_finalisation(cursor, company_id, draft_id):
    cursor.execute(
        """
        SELECT finalised_at, review_notes FROM vat_review_finalisations
        WHERE company_id = %s AND draft_id = %s
        """,
        (company_id, draft_id)
    )
    result = cursor.fetchone()
    if result:
        result['notes'] = json.loads(result['review_notes'])
    return result


def finalise_vat_review(connection, cursor, company_id, user_id, draft_id, start, end,
                        current_hash, worksheet, schedules, form):
    saved_url = url_for('vat201_review', draft_id=draft_id)
    cursor.execute(
        """
        SELECT snapshot_hash, period_start, period_end FROM vat_review_drafts
        WHERE company_id = %s AND draft_id = %s FOR UPDATE
        """,
        (company_id, draft_id)
    )
    saved = cursor.fetchone()
    if not saved:
        flash('Saved VAT draft not found for this company.', 'error')
        return redirect(url_for('vat201_review'))

    if load_finalisation(cursor, company_id, draft_id):
        flash('This VAT review has already been finalised.', 'success')
        return redirect(saved_url)

    if (saved['period_start'] != start or saved['period_end'] != end
            or worksheet['document_difference'] is None
            or not compare_digest(saved['snapshot_hash'], current_hash)):
        flash('The figures or VAT settings have changed. Save a new draft before finalising.', 'error')
        return redirect(saved_url)
    if form.get('confirm_review') != '1':
        flash('Confirm the review and selected date range before finalising.', 'error')
        return redirect(saved_url)

    notes = []
    for index, row in enumerate(review_rows(schedules)):
        reason = form.get(f'exclusion_{index}', '').strip()
        if not reason or len(reason) > 250:
            flash('Enter an exclusion reason of up to 250 characters for each flagged ledger line.', 'error')
            return redirect(saved_url)
        notes.append({'journal_entry_id': row['journal_entry_id'], 'reason': reason})

    cursor.execute(
        """
        SELECT draft_id FROM vat_review_finalisations
        WHERE company_id = %s AND period_start <= %s AND period_end >= %s
        LIMIT 1
        """,
        (company_id, end, start)
    )
    if cursor.fetchone():
        flash('A finalised review already overlaps this period.', 'error')
        return redirect(saved_url)

    cursor.execute(
        """
        INSERT INTO vat_review_finalisations (
            draft_id, company_id, period_start, period_end, review_notes, finalised_by_user_id
        ) VALUES (%s, %s, %s, %s, %s, %s)
        """,
        (draft_id, company_id, start, end, json.dumps(notes), user_id)
    )
    cursor.execute(
        """
        INSERT INTO audit_logs (user_id, company_id, action, description)
        VALUES (%s, %s, %s, %s)
        """,
        (user_id, company_id, 'vat_review_finalised', f'VAT review draft {draft_id} finalised.')
    )
    connection.commit()
    flash('VAT review finalised. The review CSV is ready to download.', 'success')
    return redirect(saved_url)


def csv_text(value):
    text = str(value or '')
    return "'" + text if text.lstrip().startswith(('=', '+', '-', '@')) or text.startswith(('\t', '\r', '\n')) else text


def export_finalised_vat_review(company, saved, finalisation, schedules, worksheet):
    buffer = io.StringIO(newline='')
    writer = csv.writer(buffer)
    writer.writerow(['KCF finalised VAT review worksheet'])
    writer.writerow(['Company', csv_text(company['registered_name'])])
    writer.writerow(['Draft ID', saved['draft_id']])
    writer.writerow(['From', saved['period_start'], 'To', saved['period_end']])
    writer.writerow(['Finalised at', finalisation['finalised_at']])
    writer.writerow(['Input VAT on linked documents', worksheet['input_vat']])
    writer.writerow(['Output VAT on linked documents', worksheet['output_vat']])
    writer.writerow(['Output less input on linked documents', worksheet['document_difference']])
    writer.writerow([])
    writer.writerow(['Account', 'Date', 'Source', 'Reference', 'Journal', 'Journal ID', 'Document journal ID', 'Payment journal ID', 'VAT movement (R)', 'Review decision', 'Reason'])
    reasons = iter(finalisation['notes'])
    for code in ('1300', '2100'):
        schedule = schedules[code]
        for group in ('documents', 'other'):
            for row in schedule[group]:
                other = group == 'other'
                reason = next(reasons)['reason'] if other else ''
                writer.writerow([
                    code, row['entry_date'], csv_text(row['source']), csv_text(row['reference']),
                    csv_text(row['entry_number']), row['journal_entry_id'],
                    row.get('vat_document_journal_id') or row['journal_entry_id'],
                    row.get('vat_payment_journal_id') or '', row['amount'],
                    'Excluded after review' if other else 'Included', csv_text(reason)
                ])
    return Response(
        buffer.getvalue().encode('utf-8-sig'),
        content_type='text/csv; charset=utf-8',
        headers={'Content-Disposition': f'attachment; filename="KCF_VAT_Review_{saved["draft_id"]}.csv"',
                 'Cache-Control': 'private, no-store'}
    )


def export_vat_preparation_pack(company, saved, finalisation, schedules, worksheet):
    detail = export_finalised_vat_review(company, saved, finalisation, schedules, worksheet)
    summary = io.StringIO(newline='')
    writer = csv.writer(summary)
    writer.writerow(['KCF VAT preparation', 'Internal schedules for manual review'])
    writer.writerow(['Company', csv_text(company['registered_name'])])
    writer.writerow(['Draft', saved['draft_id']])
    writer.writerow(['Period start', saved['period_start'], 'Period end', saved['period_end']])
    writer.writerow(['Control account', 'Included VAT', 'Excluded movements', 'Total ledger movement'])
    for code in ('1300', '2100'):
        schedule = schedules[code]
        writer.writerow([code, schedule['document_total'], schedule['other_total'],
                         schedule['document_total'] + schedule['other_total']])
    writer.writerow(['Output less input on included documents', worksheet['document_difference']])
    archive = io.BytesIO()
    with ZipFile(archive, 'w', compression=ZIP_DEFLATED) as output:
        output.writestr('vat-control-reconciliation.csv', summary.getvalue().encode('utf-8-sig'))
        output.writestr('vat-source-schedule-and-review.csv', detail.get_data())
    return Response(
        archive.getvalue(), content_type='application/zip',
        headers={'Content-Disposition': f'attachment; filename="KCF_VAT_Preparation_{saved["draft_id"]}.zip"',
                 'Cache-Control': 'private, no-store'}
    )

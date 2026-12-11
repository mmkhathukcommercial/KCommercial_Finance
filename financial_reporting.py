from calendar import month_name
from datetime import date
from decimal import Decimal


ZERO = Decimal('0.00')


def fiscal_year_start(as_of, year_end_month):
    months = list(month_name)
    end_month = months.index(year_end_month) if year_end_month in months[1:] else 12
    start_month = end_month % 12 + 1
    return date(as_of.year - (as_of.month < start_month), start_month, 1)


def posted_account_balances(cursor, company_id, as_of, date_from=None):
    cursor.execute(
        """
        SELECT a.account_id, a.account_code, a.account_name, a.account_type,
               a.account_subtype, a.account_status,
               COALESCE(t.net_balance, 0) AS net_balance,
               COALESCE(t.period_balance, 0) AS period_balance
        FROM accounts AS a
        LEFT JOIN (
            SELECT jl.account_id, SUM(jl.debit - jl.credit) AS net_balance,
                   SUM(CASE WHEN je.entry_date >= %s THEN jl.debit - jl.credit ELSE 0 END)
                       AS period_balance
            FROM journal_entries AS je
            INNER JOIN journal_lines AS jl ON jl.journal_entry_id = je.journal_entry_id
            WHERE je.company_id = %s AND je.entry_status = 'posted' AND je.entry_date <= %s
            GROUP BY jl.account_id
        ) AS t ON t.account_id = a.account_id
        WHERE a.company_id = %s
        ORDER BY a.account_code, a.account_id
        """,
        (date_from or as_of, company_id, as_of, company_id)
    )
    return cursor.fetchall()


def financial_totals(accounts):
    groups = {name: [] for name in ('income', 'cost_of_sales', 'expenses', 'assets', 'liabilities', 'equity')}
    totals = dict.fromkeys(groups, ZERO)
    trial_debits = trial_credits = opening_earnings = ZERO

    for account in accounts:
        balance = Decimal(str(account['net_balance']))
        period = Decimal(str(account['period_balance']))
        trial_debits += max(balance, ZERO)
        trial_credits += max(-balance, ZERO)
        account_type = account['account_type']
        if account_type in ('Income', 'Expense'):
            opening_earnings += period - balance
            if account_type == 'Income':
                group, amount = 'income', -period
            elif (account['account_subtype'] or '').strip().casefold() == 'direct expense':
                group, amount = 'cost_of_sales', period
            else:
                group, amount = 'expenses', period
        else:
            group = {'Asset': 'assets', 'Liability': 'liabilities', 'Equity': 'equity'}[account_type]
            amount = balance if account_type == 'Asset' else -balance

        if amount:
            groups[group].append(dict(account, amount=amount))
            totals[group] += amount

    gross_profit = totals['income'] - totals['cost_of_sales']
    net_profit = gross_profit - totals['expenses']
    total_equity = totals['equity'] + opening_earnings + net_profit
    liabilities_and_equity = totals['liabilities'] + total_equity
    return dict(groups=groups, totals=totals, gross_profit=gross_profit, net_profit=net_profit,
                opening_earnings=opening_earnings, total_equity=total_equity,
                liabilities_and_equity=liabilities_and_equity,
                balance_difference=totals['assets'] - liabilities_and_equity,
                trial_debits=trial_debits, trial_credits=trial_credits)

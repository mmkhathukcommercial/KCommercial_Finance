
USE KCommercial_Finance_Test;


-- PLATFORM ADMINISTRATOR
-- Full platform administration permissions

INSERT INTO role_permissions (role_id, permission_id)
SELECT 1, permission_id
FROM permissions;


-- BUSINESS OWNER
-- Company, accounting, payroll and HR management

INSERT INTO role_permissions (role_id, permission_id)
SELECT 2, permission_id
FROM permissions
WHERE permission_name IN (
    'view_dashboard',
    'manage_own_profile',
    'create_company',
    'view_company',
    'edit_company',
    'manage_company_users',
    'invite_employees',
    'remove_company_users',
    'view_accounting',
    'manage_cashbook',
    'manage_invoices',
    'manage_customers',
    'manage_suppliers',
    'manage_journals',
    'manage_bank_reconciliation',
    'view_financial_reports',
    'prepare_financial_statements',
    'finalise_financial_statements',
    'manage_vat',
    'manage_tax',
    'view_tax_compliance',
    'manage_payroll',
    'view_payroll',
    'manage_hr',
    'view_employee_records',
    'view_audit_logs'
);


-- ACCOUNTANT / BOOKKEEPER
-- Accounting, bookkeeping, tax and financial statements

INSERT INTO role_permissions (role_id, permission_id)
SELECT 3, permission_id
FROM permissions
WHERE permission_name IN (
    'view_dashboard',
    'manage_own_profile',
    'view_company',
    'view_accounting',
    'manage_cashbook',
    'manage_invoices',
    'manage_customers',
    'manage_suppliers',
    'manage_journals',
    'manage_bank_reconciliation',
    'view_financial_reports',
    'prepare_financial_statements',
    'finalise_financial_statements',
    'manage_vat',
    'manage_tax',
    'view_tax_compliance'
);


-- SERVICE PROVIDER
-- Marketplace management

INSERT INTO role_permissions (role_id, permission_id)
SELECT 4, permission_id
FROM permissions
WHERE permission_name IN (
    'view_dashboard',
    'manage_own_profile',
    'manage_provider_profile',
    'manage_services',
    'manage_enquiries',
    'manage_bookings',
    'manage_payments'
);


-- INDIVIDUAL TAXPAYER
-- Personal tax information and compliance

INSERT INTO role_permissions (role_id, permission_id)
SELECT 5, permission_id
FROM permissions
WHERE permission_name IN (
    'view_dashboard',
    'manage_own_profile',
    'manage_tax',
    'view_tax_compliance'
);


-- EMPLOYEE
-- Basic access only.
-- Additional permissions will be assigned by the company administrator.

INSERT INTO role_permissions (role_id, permission_id)
SELECT 6, permission_id
FROM permissions
WHERE permission_name IN (
    'view_dashboard',
    'manage_own_profile'
);

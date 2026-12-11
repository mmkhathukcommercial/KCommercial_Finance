
USE KCommercial_Finance_Test;


-- GENERAL ACCOUNT PERMISSIONS

INSERT INTO permissions (permission_name, description)
VALUES
('view_dashboard', 'View the system dashboard'),
('manage_own_profile', 'Manage personal account details');


-- COMPANY MANAGEMENT

INSERT INTO permissions (permission_name, description)
VALUES
('create_company', 'Register a new company'),
('view_company', 'View company information'),
('edit_company', 'Edit company information'),
('manage_company_users', 'Add and manage company users'),
('invite_employees', 'Invite employees to a company'),
('remove_company_users', 'Remove company users');


-- ACCOUNTING

INSERT INTO permissions (permission_name, description)
VALUES
('view_accounting', 'Access accounting modules'),
('manage_cashbook', 'Manage cashbook transactions'),
('manage_invoices', 'Create and manage invoices'),
('manage_customers', 'Manage customers and debtors'),
('manage_suppliers', 'Manage suppliers and creditors'),
('manage_journals', 'Create and manage journals'),
('manage_bank_reconciliation', 'Perform bank reconciliations'),
('view_financial_reports', 'View financial reports'),
('prepare_financial_statements', 'Prepare financial statements'),
('finalise_financial_statements', 'Finalise financial statements');


-- TAX

INSERT INTO permissions (permission_name, description)
VALUES
('manage_vat', 'Manage VAT records'),
('manage_tax', 'Manage tax information'),
('view_tax_compliance', 'View tax compliance information');


-- PAYROLL AND HR

INSERT INTO permissions (permission_name, description)
VALUES
('manage_payroll', 'Manage payroll'),
('view_payroll', 'View payroll information'),
('manage_hr', 'Manage human resources'),
('view_employee_records', 'View employee records');


-- MARKETPLACE

INSERT INTO permissions (permission_name, description)
VALUES
('manage_provider_profile', 'Manage service provider profile'),
('manage_services', 'Manage marketplace services'),
('manage_enquiries', 'Manage service enquiries'),
('manage_bookings', 'Manage service bookings'),
('manage_payments', 'Manage marketplace payments');


-- PLATFORM ADMINISTRATION

INSERT INTO permissions (permission_name, description)
VALUES
('manage_platform_users', 'Manage platform users'),
('manage_system_roles', 'Manage system roles'),
('manage_permissions', 'Manage system permissions'),
('view_audit_logs', 'View platform audit logs');

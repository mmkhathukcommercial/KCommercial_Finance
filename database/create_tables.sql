Use KCommercial_Finace;

-- 1. USERS TABLE
-- Store all registered platform users

CREATE TABLE IF NOT EXISTS users (
    user_id INT AUTO_INCREMENT PRIMARY KEY,
    first_name VARCHAAR(100) NOT NULL,
    last_name VARCHAAR(100) NOT NULL,
    email VARCHAAR(150) NOT NULL UNIQUE,
    phone_number VARCHAAR(20),
    identity_type ENUM('SA_ID', 'PASSPORT'),
    identity_number VARCHAAR(30) UNIQUE,
    password_hash VARCHAAR(255) NOT NULL,

    account_status ENUM(
        'active',
        'inactive',
        'suspended'
    ) DEFAULT 'active',

    create_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    uodated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
);

-- 2. ROLES TABLE
--Stores the different system roles

CREATE TABLE IF NOT EXISTS roles (
    role_id INT AUTO_INCREMENT PRIMARY KEY,
    role_name (VARCHAAR) NOT NULL UNIQUE,
);

-- 3. USER ROLES TABLE
-- Stores a user's general account type

CREATE TABLE IF NOT EXISTS user_roles (
    userrole_id INT AUTO_INCREMENT PRIMARY KEY,
    user_id INT NOT NULL,
    role_id INT NOT NULL,

    assigned_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (user_id)
        REFERENCES users(user_id),

    FOREIGN KEY (role_id)
        REFERENCES users(role_id),

    UNIQUE (user_id, role_id)
);

-- 4. COMPANIES TABLE
-- Stores registered business information

CREATE TABLE IF NOT EXISTS companies (
    company_id INT AUTO_INCREMENT PRIMARY KEY,

    registered_name VARCHAR(200) NOT NULL,
    trading_name VARCHAR(200),

    registration_number VARCHAR(100) UNIQUE,
    business_type VARCHAR(100),
    industry VARCHAR(150),

    business_email VARCHAR(150),
    business_phone VARCHAR(20),

    physical_address VARCHAR(255),
    city VARCHAR(100),
    province VARCHAR(100),
    postal_code VARCHAR(20),

    website VARCHAR(255),

    income_tax_number VARCHAR(100),
    vat_registered ENUM('Yes', 'No'),
    vat_number VARCHAR(100),
    paye_number VARCHAR(100),
    uif_number VARCHAR(100),
    sdl_number VARCHAR(100),

    company_status ENUM(
        'active',
        'inactive',
        'suspended'
    ) DEFAULT 'active',

    created_by_user_id INT NOT NULL,

    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        ON UPDATE CURRENT_TIMESTAMP,

    FOREIGN KEY (created_by_user_id)
        REFERENCES users(user_id)
);

-- 5. COMPANY USERS TABLE
-- Connects users to companies
-- One users can access/belong to multiple companies.

CREATE TABLE IF NOT EXISTS company_users (
    membership_id INT AUTO_INCREMENT PRIMARY KEY,

    user_id INT NOT NULL,
    company_id INT NOT NULL,

    membership_status ENUM(
        'active',
        'inactive',
        'pending'
    ) DEFAULT 'active',

    invited_by_user_id INT,

    joined_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (user_id)
        REFERENCES users(user_id),

    FOREIGN KEY (company_id)
        REFERENCES companies(company_id),

    FOREIGN KEY (invited_by_user_id)
        REFERENCES users(user_id),

    UNIQUE (user_id, company_id)
);


-- 6. USER COMPANY ROLES TABLE
-- Assigns a role to a user within a particular company

CREATE TABLE IF NOT EXISTS user_company_roles (
    user_company_role_id INT AUTO_INCREMENT PRIMARY KEY,

    user_id INT NOT NULL,
    company_id INT NOT NULL,
    role_id INT NOT NULL,

    assigned_by_user_id INT,

    assigned_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (user_id, company_id)
        REFERENCES company_users(user_id, company_id),

    FOREIGN KEY (role_id)
        REFERENCES roles(role_id),

    FOREIGN KEY (assigned_by_user_id)
        REFERENCES users(user_id),

    UNIQUE (user_id, company_id, role_id)
);


-- 7. PERMISSIONS TABLE
-- Stores individual system permissions

CREATE TABLE IF NOT EXISTS permissions (
    permission_id INT AUTO_INCREMENT PRIMARY KEY,

    permission_name VARCHAR(150) NOT NULL UNIQUE,
    description VARCHAR(255)
);


-- 8. ROLE PERMISSIONS TABLE
-- Connects roles to their allowed permissions

CREATE TABLE IF NOT EXISTS role_permissions (
    role_permission_id INT AUTO_INCREMENT PRIMARY KEY,

    role_id INT NOT NULL,
    permission_id INT NOT NULL,

    FOREIGN KEY (role_id)
        REFERENCES roles(role_id),

    FOREIGN KEY (permission_id)
        REFERENCES permissions(permission_id),

    UNIQUE (role_id, permission_id)
);


-- 9. EMPLOYEE INVITATIONS TABLE
-- Manages invitations sent by company administrators

CREATE TABLE IF NOT EXISTS employee_invitations (
    invitation_id INT AUTO_INCREMENT PRIMARY KEY,

    company_id INT NOT NULL,
    invited_by_user_id INT NOT NULL,

    employee_email VARCHAR(150) NOT NULL,
    employee_first_name VARCHAR(100),
    employee_last_name VARCHAR(100),

    token_hash VARCHAR(255) NOT NULL UNIQUE,

    invitation_status ENUM(
        'pending',
        'accepted',
        'expired',
        'revoked'
    ) DEFAULT 'pending',

    expires_at DATETIME NOT NULL,
    accepted_at DATETIME,

    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (company_id)
        REFERENCES companies(company_id),

    FOREIGN KEY (invited_by_user_id)
        REFERENCES users(user_id)
);


-- 10. AUDIT LOGS TABLE
-- Records important activities performed on the platform

CREATE TABLE IF NOT EXISTS audit_logs (
    audit_id BIGINT AUTO_INCREMENT PRIMARY KEY,

    user_id INT,
    company_id INT,

    action VARCHAR(150) NOT NULL,
    description TEXT,

    ip_address VARCHAR(45),

    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (user_id)
        REFERENCES users(user_id),

    FOREIGN KEY (company_id)
        REFERENCES companies(company_id)
);

-- 10. ACCOUNTANT PROFILE TABLES
-- Record the profile of the accountant 

CREATE TABLE IF NOT EXISTS accountant_profiles (
    accountant_profile_id INT AUTO_INCREMENT PRIMARY KEY,
    user_id INT NOT NULL UNIQUE,

    residential_address VARCHAR(255) NOT NULL,

    professional_role VARCHAR(100) NOT NULL,
    qualification VARCHAR(100) NOT NULL,
    qualification_name VARCHAR(200) NOT NULL,
    institution VARCHAR(200) NOT NULL,
    completion_year YEAR NOT NULL,

    professional_body VARCHAR(100),
    membership_number VARCHAR(100),
    professional_status VARCHAR(50),

    experience VARCHAR(50) NOT NULL,
    current_employer VARCHAR(200),
    job_title VARCHAR(150),

    verification_consent_at DATETIME NOT NULL,

    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        ON UPDATE CURRENT_TIMESTAMP,

    FOREIGN KEY (user_id)
        REFERENCES users(user_id)
        ON DELETE CASCADE
);


CREATE TABLE IF NOT EXISTS accountant_services (
    accountant_service_id INT AUTO_INCREMENT PRIMARY KEY,
    user_id INT NOT NULL,
    service_name VARCHAR(150) NOT NULL,

    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (user_id)
        REFERENCES users(user_id)
        ON DELETE CASCADE,

    UNIQUE (user_id, service_name)
);

-- 12. INDIVIDUAL TAXPAYER TABLES
-- Record the individual taxpayer data 

CREATE TABLE IF NOT EXISTS individual_taxpayer_profiles (
    taxpayer_profile_id INT AUTO_INCREMENT PRIMARY KEY,
    user_id INT NOT NULL UNIQUE,

    date_of_birth DATE NOT NULL,
    residential_address VARCHAR(255) NOT NULL,
    city VARCHAR(100) NOT NULL,
    province VARCHAR(50) NOT NULL,

    tax_reference VARCHAR(30) NULL,
    taxpayer_type VARCHAR(50) NOT NULL,
    employment_status VARCHAR(50) NOT NULL,

    additional_information TEXT NULL,

    terms_accepted_at DATETIME NOT NULL,
    privacy_accepted_at DATETIME NOT NULL,
    information_consent_at DATETIME NOT NULL,

    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        ON UPDATE CURRENT_TIMESTAMP,

    CONSTRAINT fk_taxpayer_profile_user
        FOREIGN KEY (user_id)
        REFERENCES users(user_id)
        ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS taxpayer_income_sources (
    income_source_id INT AUTO_INCREMENT PRIMARY KEY,
    user_id INT NOT NULL,
    income_source VARCHAR(50) NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT fk_income_source_user
        FOREIGN KEY (user_id)
        REFERENCES users(user_id)
        ON DELETE CASCADE,

    UNIQUE (user_id, income_source)
);

CREATE TABLE IF NOT EXISTS taxpayer_services (
    taxpayer_service_id INT AUTO_INCREMENT PRIMARY KEY,
    user_id INT NOT NULL,
    service_name VARCHAR(100) NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT fk_taxpayer_service_user
        FOREIGN KEY (user_id)
        REFERENCES users(user_id)
        ON DELETE CASCADE,

    UNIQUE (user_id, service_name)
);

-- 13. SERVICE PROVIDER TABLES
-- Records the Service Provider data

CREATE TABLE IF NOT EXISTS service_provider_profiles (
    provider_profile_id INT AUTO_INCREMENT PRIMARY KEY,
    user_id INT NOT NULL UNIQUE,

    provider_type VARCHAR(50) NOT NULL,
    business_name VARCHAR(200) NOT NULL,
    trading_name VARCHAR(200),
    registration_number VARCHAR(100),

    business_email VARCHAR(150),
    business_phone VARCHAR(20),
    physical_address VARCHAR(255) NOT NULL,
    city VARCHAR(100) NOT NULL,
    province VARCHAR(100) NOT NULL,
    website VARCHAR(255),

    category VARCHAR(100) NOT NULL,
    services TEXT NOT NULL,
    description TEXT NOT NULL,
    experience VARCHAR(50) NOT NULL,
    delivery_method VARCHAR(50) NOT NULL,
    service_areas TEXT NOT NULL,
    operating_hours VARCHAR(150),

    terms_accepted_at DATETIME NOT NULL,
    privacy_accepted_at DATETIME NOT NULL,
    verification_consent_at DATETIME NOT NULL,

    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        ON UPDATE CURRENT_TIMESTAMP,

    CONSTRAINT fk_service_provider_user
        FOREIGN KEY (user_id)
        REFERENCES users(user_id)
        ON DELETE CASCADE
);

-- 14. NOTIFICATIONS TABLE
-- stores notifications for different users in the system.

CREATE TABLE IF NOT EXISTS notifications (
    notification_id INT AUTO_INCREMENT PRIMARY KEY,
    user_id INT NOT NULL,
    company_id INT NULL,
    title VARCHAR(150) NOT NULL,
    message TEXT NOT NULL,
    is_read BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (user_id) REFERENCES users(user_id),
    FOREIGN KEY (company_id) REFERENCES companies(company_id)
);

-- 15. ACCOUNTS TABLE
-- accounts table will store the accounts belonging to each business

CREATE TABLE IF NOT EXISTS accounts (
    account_id INT AUTO_INCREMENT PRIMARY KEY,
    company_id INT NOT NULL,
    account_code VARCHAR(20) NOT NULL,
    account_name VARCHAR(100) NOT NULL,

    account_type ENUM(
        'Asset',
        'Liability',
        'Equity',
        'Income',
        'Expense'
    ) NOT NULL,

    account_subtype VARCHAR(50),
    description VARCHAR(255),
    is_system_account BOOLEAN DEFAULT FALSE,
    account_status ENUM('active', 'inactive') DEFAULT 'active',

    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        ON UPDATE CURRENT_TIMESTAMP,

    CONSTRAINT fk_accounts_company
        FOREIGN KEY (company_id)
        REFERENCES companies(company_id),

    CONSTRAINT unique_company_account_code
        UNIQUE (company_id, account_code),

    CONSTRAINT unique_company_account_name
        UNIQUE (company_id, account_name)
);

-- 16. JURNAL ENTRIES TABLE
-- journal entries records the main details of every accounting transaction

CREATE TABLE IF NOT EXISTS journal_entries (
    journal_entry_id INT AUTO_INCREMENT PRIMARY KEY,
    company_id INT NOT NULL,

    entry_number VARCHAR(50) NOT NULL,
    reference_number VARCHAR(100),
    entry_date DATE NOT NULL,
    description VARCHAR(255),

    entry_status ENUM(
        'draft',
        'posted',
        'reversed'
    ) DEFAULT 'draft',

    created_by_user_id INT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        ON UPDATE CURRENT_TIMESTAMP,

    CONSTRAINT fk_journal_company
        FOREIGN KEY (company_id)
        REFERENCES companies(company_id),

    CONSTRAINT fk_journal_user
        FOREIGN KEY (created_by_user_id)
        REFERENCES users(user_id),

    CONSTRAINT unique_company_entry_number
        UNIQUE (company_id, entry_number),

    INDEX idx_journal_company_date (company_id, entry_date),
    INDEX idx_journal_status (entry_status)
);

-- 17. JOURNAL LINES 
-- journal lines stores the actual debit and credit amounts for each transaction

CREATE TABLE IF NOT EXISTS journal_lines (
    journal_line_id INT AUTO_INCREMENT PRIMARY KEY,

    journal_entry_id INT NOT NULL,
    account_id INT NOT NULL,

    line_description VARCHAR(255),

    debit DECIMAL(15,2) DEFAULT 0.00,
    credit DECIMAL(15,2) DEFAULT 0.00,

    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT fk_journal_lines_entry
        FOREIGN KEY (journal_entry_id)
        REFERENCES journal_entries(journal_entry_id),

    CONSTRAINT fk_journal_lines_account
        FOREIGN KEY (account_id)
        REFERENCES accounts(account_id),

    CONSTRAINT chk_journal_line_amounts
        CHECK (
            debit >= 0
            AND credit >= 0
            AND (
                (debit > 0 AND credit = 0)
                OR
                (credit > 0 AND debit = 0)
            )
        ),

    INDEX idx_journal_lines_entry (journal_entry_id),
    INDEX idx_journal_lines_account (account_id)
);

-- 18. TASKS TABLE
-- tasks store business tasks and reminders displayed on the Business Owner dashboard

CREATE TABLE IF NOT EXISTS tasks (
    task_id INT AUTO_INCREMENT PRIMARY KEY,

    company_id INT NOT NULL,
    assigned_to_user_id INT,
    created_by_user_id INT,

    task_title VARCHAR(150) NOT NULL,
    task_description TEXT,

    task_priority ENUM(
        'low',
        'medium',
        'high',
        'urgent'
    ) DEFAULT 'medium',

    task_status ENUM(
        'pending',
        'in_progress',
        'completed',
        'cancelled'
    ) DEFAULT 'pending',

    due_date DATE,

    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        ON UPDATE CURRENT_TIMESTAMP,

    CONSTRAINT fk_tasks_company
        FOREIGN KEY (company_id)
        REFERENCES companies(company_id),

    CONSTRAINT fk_tasks_assigned_user
        FOREIGN KEY (assigned_to_user_id)
        REFERENCES users(user_id),

    CONSTRAINT fk_tasks_created_user
        FOREIGN KEY (created_by_user_id)
        REFERENCES users(user_id),

    INDEX idx_tasks_company (company_id),
    INDEX idx_tasks_due_date (due_date),
    INDEX idx_tasks_status (task_status)
);

-- 19. COMPANY DIERECTOR TABLE
-- Records the details of the company directors

CREATE TABLE IF NOT EXISTS company_directors (
    director_id INT AUTO_INCREMENT PRIMARY KEY,
    company_id INT NOT NULL,
    director_name VARCHAR(150) NOT NULL,
    director_id_number VARCHAR(20),
    director_position VARCHAR(100),
    director_email VARCHAR(150),
    director_phone VARCHAR(20),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT fk_director_company
        FOREIGN KEY (company_id)
        REFERENCES companies(company_id)
        ON DELETE CASCADE
);

-- 20. COMPANY OWNERS TABLES
-- Keep the owners data 

CREATE TABLE IF NOT EXISTS company_owners (
    owner_id INT AUTO_INCREMENT PRIMARY KEY,
    company_id INT NOT NULL,
    owner_name VARCHAR(150) NOT NULL,
    owner_id_number VARCHAR(20),
    ownership_percentage DECIMAL(5,2) NOT NULL,
    owner_email VARCHAR(150),
    owner_phone VARCHAR(20),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT fk_owner_company
        FOREIGN KEY (company_id)
        REFERENCES companies(company_id)
        ON DELETE CASCADE,

    CONSTRAINT chk_ownership_percentage
        CHECK (
            ownership_percentage > 0
            AND ownership_percentage <= 100
        )
);

-- 21. CUSTOMER AND SUMPLIER PAYEMENT TERMS
-- allows each business to define how long customers have to pay and when the business pays suppliers.

CREATE TABLE IF NOT EXISTS company_payment_terms (
    payment_term_id INT AUTO_INCREMENT PRIMARY KEY,
    company_id INT NOT NULL,

    party_type ENUM('customer', 'supplier') NOT NULL,
    term_name VARCHAR(100) NOT NULL,
    credit_days INT NOT NULL DEFAULT 0,

    early_payment_discount_percent DECIMAL(5,2) NULL,
    early_payment_discount_days INT NULL,

    description TEXT NULL,
    is_default BOOLEAN NOT NULL DEFAULT FALSE,
    term_status ENUM('active', 'inactive') NOT NULL DEFAULT 'active',

    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        ON UPDATE CURRENT_TIMESTAMP,

    CONSTRAINT fk_payment_terms_company
        FOREIGN KEY (company_id)
        REFERENCES companies(company_id)
        ON DELETE CASCADE,

    INDEX idx_payment_terms_company (company_id),
    INDEX idx_payment_terms_type (company_id, party_type)
);

-- 22. COMPANY FINANCING ARRANGEMENTS
-- records business loans and other financing arrangements.

CREATE TABLE IF NOT EXISTS company_financing (
    financing_id INT AUTO_INCREMENT PRIMARY KEY,
    company_id INT NOT NULL,

    financing_type ENUM(
        'business_loan',
        'overdraft',
        'asset_finance',
        'vehicle_finance',
        'mortgage',
        'other'
    ) NOT NULL,

    lender_name VARCHAR(200) NOT NULL,
    agreement_reference VARCHAR(100) NULL,

    original_amount DECIMAL(15,2) NOT NULL,
    outstanding_amount DECIMAL(15,2) NULL,
    interest_rate DECIMAL(7,4) NULL,

    monthly_installment DECIMAL(15,2) NULL,

    start_date DATE NULL,
    end_date DATE NULL,

    repayment_frequency ENUM(
        'weekly',
        'fortnightly',
        'monthly',
        'quarterly',
        'other'
    ) NULL,

    security_description TEXT NULL,
    financing_status ENUM(
        'active',
        'settled',
        'defaulted',
        'cancelled'
    ) NOT NULL DEFAULT 'active',

    notes TEXT NULL,

    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        ON UPDATE CURRENT_TIMESTAMP,

    CONSTRAINT fk_financing_company
        FOREIGN KEY (company_id)
        REFERENCES companies(company_id)
        ON DELETE CASCADE,

    INDEX idx_financing_company (company_id)
);

-- 23. COMPANY BANK ACCOUNTS
-- stores their details separately from the accounting Chart of Accounts.

CREATE TABLE IF NOT EXISTS company_bank_accounts (
    bank_account_id INT AUTO_INCREMENT PRIMARY KEY,
    company_id INT NOT NULL,

    bank_name VARCHAR(150) NOT NULL,
    account_holder VARCHAR(200) NOT NULL,
    account_number VARCHAR(50) NOT NULL,

    account_type ENUM(
        'current',
        'savings',
        'transmission',
        'credit_card',
        'other'
    ) NOT NULL,

    branch_code VARCHAR(20) NULL,
    swift_code VARCHAR(20) NULL,
    currency_code VARCHAR(3) NOT NULL DEFAULT 'ZAR',

    is_default BOOLEAN NOT NULL DEFAULT FALSE,

    account_status ENUM(
        'active',
        'inactive',
        'closed'
    ) NOT NULL DEFAULT 'active',

    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        ON UPDATE CURRENT_TIMESTAMP,

    CONSTRAINT fk_bank_accounts_company
        FOREIGN KEY (company_id)
        REFERENCES companies(company_id)
        ON DELETE CASCADE,

    INDEX idx_bank_accounts_company (company_id)
);

-- 24. COMPANY VAT SETTINGS
-- records VAT registration and the applicable accounting basis.

CREATE TABLE IF NOT EXISTS company_vat_settings (
    vat_setting_id INT AUTO_INCREMENT PRIMARY KEY,
    company_id INT NOT NULL UNIQUE,

    vat_registered ENUM('Yes', 'No') NOT NULL DEFAULT 'No',
    vat_number VARCHAR(100) NULL,

    vat_method ENUM(
        'invoice_basis',
        'payments_basis'
    ) NULL,

    vat_period_frequency ENUM(
        'monthly',
        'bi_monthly',
        'six_monthly'
    ) NULL,

    effective_date DATE NULL,
    notes TEXT NULL,

    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        ON UPDATE CURRENT_TIMESTAMP,

    CONSTRAINT fk_vat_settings_company
        FOREIGN KEY (company_id)
        REFERENCES companies(company_id)
        ON DELETE CASCADE
);

-- 25. COMPANY PAYROLL SETTINGS
-- records how frequently the business intends to process payroll.

CREATE TABLE IF NOT EXISTS company_payroll_settings (
    payroll_setting_id INT AUTO_INCREMENT PRIMARY KEY,
    company_id INT NOT NULL UNIQUE,

    payroll_required ENUM('Yes', 'No') NOT NULL DEFAULT 'No',

    payroll_frequency ENUM(
        'weekly',
        'fortnightly',
        'monthly'
    ) NULL,

    payroll_day INT NULL,
    payroll_start_date DATE NULL,

    notes TEXT NULL,

    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        ON UPDATE CURRENT_TIMESTAMP,

    CONSTRAINT fk_payroll_settings_company
        FOREIGN KEY (company_id)
        REFERENCES companies(company_id)
        ON DELETE CASCADE
);

-- 26. BANK RECONCILIATION TABLE
-- 

CREATE TABLE IF NOT EXISTS bank_reconciliations (
    reconciliation_id INT AUTO_INCREMENT PRIMARY KEY,
    company_id INT NOT NULL,
    bank_account_id INT NOT NULL,
    ledger_account_id INT NOT NULL,

    statement_start_date DATE NOT NULL,
    statement_end_date DATE NOT NULL,

    statement_opening_balance DECIMAL(15,2) NOT NULL DEFAULT 0.00,
    statement_closing_balance DECIMAL(15,2) NOT NULL DEFAULT 0.00,

    ledger_opening_balance DECIMAL(15,2) NOT NULL DEFAULT 0.00,
    ledger_closing_balance DECIMAL(15,2) NOT NULL DEFAULT 0.00,

    reconciliation_status ENUM(
        'draft',
        'completed',
        'cancelled'
    ) NOT NULL DEFAULT 'draft',

    created_by_user_id INT NOT NULL,
    completed_at DATETIME NULL,

    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        ON UPDATE CURRENT_TIMESTAMP,

    CONSTRAINT fk_reconciliation_company
        FOREIGN KEY (company_id)
        REFERENCES companies(company_id),

    CONSTRAINT fk_reconciliation_bank
        FOREIGN KEY (bank_account_id)
        REFERENCES company_bank_accounts(bank_account_id),

    CONSTRAINT fk_reconciliation_ledger
        FOREIGN KEY (company_id, ledger_account_id)
        REFERENCES accounts(company_id, account_id),

    CONSTRAINT uq_bank_reconciliation_period
        UNIQUE (bank_account_id, statement_start_date, statement_end_date)
);

-- 27. BANK STATEMENT TRANSACTIONS
-- 

CREATE TABLE IF NOT EXISTS bank_statement_transactions (
    statement_transaction_id INT AUTO_INCREMENT PRIMARY KEY,
    reconciliation_id INT NOT NULL,

    transaction_date DATE NOT NULL,
    description VARCHAR(255) NOT NULL,
    reference_number VARCHAR(100) NULL,

    deposit DECIMAL(15,2) NOT NULL DEFAULT 0.00,
    withdrawal DECIMAL(15,2) NOT NULL DEFAULT 0.00,

    matched_journal_line_id INT NULL,

    match_status ENUM(
        'unmatched',
        'matched',
        'ignored'
    ) NOT NULL DEFAULT 'unmatched',

    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT fk_statement_reconciliation
        FOREIGN KEY (reconciliation_id)
        REFERENCES bank_reconciliations(reconciliation_id)
        ON DELETE CASCADE,

    CONSTRAINT fk_statement_journal_line
        FOREIGN KEY (matched_journal_line_id)
        REFERENCES journal_lines(journal_line_id),

    CONSTRAINT uq_matched_journal_line
        UNIQUE (matched_journal_line_id),

    CONSTRAINT chk_statement_amounts
        CHECK (
            deposit >= 0
            AND withdrawal >= 0
            AND NOT (deposit > 0 AND withdrawal > 0)
        )
);

-- 28. CUSTOMERS TABLE
-- store individual and business customers separately for each company.

CREATE TABLE IF NOT EXISTS customers (
    customer_id INT NOT NULL AUTO_INCREMENT,
    company_id INT NOT NULL,

    customer_code VARCHAR(50) NOT NULL,
    customer_type ENUM('individual', 'business') NOT NULL,

    first_name VARCHAR(100) NULL,
    last_name VARCHAR(100) NULL,

    registered_name VARCHAR(200) NULL,
    trading_name VARCHAR(200) NULL,
    registration_number VARCHAR(100) NULL,

    id_number VARCHAR(20) NULL,
    vat_number VARCHAR(100) NULL,

    contact_person VARCHAR(150) NULL,
    email VARCHAR(150) NULL,
    phone_number VARCHAR(30) NULL,
    alternative_phone VARCHAR(30) NULL,

    physical_address VARCHAR(255) NULL,
    physical_city VARCHAR(100) NULL,
    physical_province VARCHAR(100) NULL,
    physical_postal_code VARCHAR(20) NULL,

    postal_address VARCHAR(255) NULL,
    postal_city VARCHAR(100) NULL,
    postal_province VARCHAR(100) NULL,
    postal_code VARCHAR(20) NULL,

    payment_term_id INT NULL,
    credit_limit DECIMAL(15,2) NOT NULL DEFAULT 0.00,

    opening_balance DECIMAL(15,2) NOT NULL DEFAULT 0.00,
    opening_balance_date DATE NULL,

    control_account_id INT NOT NULL,

    customer_status ENUM('active', 'inactive', 'blocked')
        NOT NULL DEFAULT 'active',

    notes TEXT NULL,

    created_by_user_id INT NULL,

    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        ON UPDATE CURRENT_TIMESTAMP,

    PRIMARY KEY (customer_id),

    UNIQUE KEY uq_company_customer_code
        (company_id, customer_code),

    UNIQUE KEY uq_company_customer
        (company_id, customer_id),

    KEY idx_customers_payment_term
        (company_id, payment_term_id),

    KEY idx_customers_control_account
        (company_id, control_account_id),

    CONSTRAINT fk_customers_company
        FOREIGN KEY (company_id)
        REFERENCES companies(company_id),

    CONSTRAINT fk_customers_payment_term
        FOREIGN KEY (company_id, payment_term_id)
        REFERENCES company_payment_terms(company_id, payment_term_id),

    CONSTRAINT fk_customers_control_account
        FOREIGN KEY (company_id, control_account_id)
        REFERENCES accounts(company_id, account_id),

    CONSTRAINT fk_customers_created_by
        FOREIGN KEY (created_by_user_id)
        REFERENCES users(user_id),

    CONSTRAINT chk_customer_credit_limit
        CHECK (credit_limit >= 0),

    CONSTRAINT chk_customer_opening_balance
        CHECK (opening_balance >= 0),

    CONSTRAINT chk_customer_type_details
        CHECK (
            (
                customer_type = 'individual'
                AND first_name IS NOT NULL
                AND last_name IS NOT NULL
            )
            OR
            (
                customer_type = 'business'
                AND registered_name IS NOT NULL
            )
        )
);

-- 28. CUSTOMER TRANSACTIONS TABLE
-- 

CREATE TABLE IF NOT EXISTS customer_transactions (
    customer_transaction_id INT NOT NULL AUTO_INCREMENT,
    company_id INT NOT NULL,
    customer_id INT NOT NULL,

    transaction_number VARCHAR(50) NOT NULL,

    transaction_type ENUM(
        'invoice',
        'receipt',
        'credit_note',
        'debit_adjustment',
        'credit_adjustment',
        'opening_balance'
    ) NOT NULL,

    transaction_date DATE NOT NULL,
    due_date DATE NULL,

    reference_number VARCHAR(100) NULL,
    description VARCHAR(255) NULL,

    debit_amount DECIMAL(15,2) NOT NULL DEFAULT 0.00,
    credit_amount DECIMAL(15,2) NOT NULL DEFAULT 0.00,

    transaction_status ENUM(
        'draft',
        'posted',
        'reversed'
    ) NOT NULL DEFAULT 'draft',

    journal_entry_id INT NULL,

    created_by_user_id INT NULL,

    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        ON UPDATE CURRENT_TIMESTAMP,

    PRIMARY KEY (customer_transaction_id),

    UNIQUE KEY uq_company_customer_transaction_number
        (company_id, transaction_number),

    UNIQUE KEY uq_company_customer_transaction
        (company_id, customer_transaction_id),

    UNIQUE KEY uq_company_customer_journal
        (company_id, journal_entry_id),

    KEY idx_customer_transactions_customer
        (company_id, customer_id),

    KEY idx_customer_transactions_date
        (company_id, transaction_date),

    KEY idx_customer_transactions_status
        (transaction_status),

    CONSTRAINT fk_customer_transactions_customer
        FOREIGN KEY (company_id, customer_id)
        REFERENCES customers(company_id, customer_id),

    CONSTRAINT fk_customer_transactions_journal
        FOREIGN KEY (company_id, journal_entry_id)
        REFERENCES journal_entries(company_id, journal_entry_id),

    CONSTRAINT fk_customer_transactions_user
        FOREIGN KEY (created_by_user_id)
        REFERENCES users(user_id),

    CONSTRAINT chk_customer_transaction_amounts
        CHECK (
            (debit_amount > 0 AND credit_amount = 0)
            OR
            (credit_amount > 0 AND debit_amount = 0)
        ),

    CONSTRAINT chk_customer_posted_journal
        CHECK (
            transaction_status <> 'posted'
            OR journal_entry_id IS NOT NULL
        )
);

-- 29. CUSTOMER ALLOCATIONS
--

CREATE TABLE IF NOT EXISTS customer_allocations (
    allocation_id INT NOT NULL AUTO_INCREMENT,

    company_id INT NOT NULL,
    customer_id INT NOT NULL,

    payment_transaction_id INT NOT NULL,
    invoice_transaction_id INT NOT NULL,

    allocated_amount DECIMAL(15,2) NOT NULL,

    allocation_date DATE NOT NULL,

    allocation_status ENUM('active', 'reversed')
        NOT NULL DEFAULT 'active',

    created_by_user_id INT NULL,

    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

    PRIMARY KEY (allocation_id),

    KEY idx_customer_allocations_customer
        (company_id, customer_id),

    KEY idx_customer_allocations_payment
        (company_id, payment_transaction_id),

    KEY idx_customer_allocations_invoice
        (company_id, invoice_transaction_id),

    CONSTRAINT fk_customer_allocations_customer
        FOREIGN KEY (company_id, customer_id)
        REFERENCES customers(company_id, customer_id),

    CONSTRAINT fk_customer_allocations_payment
        FOREIGN KEY (company_id, payment_transaction_id)
        REFERENCES customer_transactions(company_id, customer_transaction_id),

    CONSTRAINT fk_customer_allocations_invoice
        FOREIGN KEY (company_id, invoice_transaction_id)
        REFERENCES customer_transactions(company_id, customer_transaction_id),

    CONSTRAINT fk_customer_allocations_user
        FOREIGN KEY (created_by_user_id)
        REFERENCES users(user_id),

    CONSTRAINT chk_customer_allocation_amount
        CHECK (allocated_amount > 0)
);

-- 30. SALES INVOICE TABLE
-- store invoice header details and connect the invoice to existing customer transaction and journal entry records

CREATE TABLE IF NOT EXISTS sales_invoices (
    sales_invoice_id INT NOT NULL AUTO_INCREMENT,
    company_id INT NOT NULL,
    customer_id INT NOT NULL,
    customer_transaction_id INT NULL,
    journal_entry_id INT NULL,

    invoice_number VARCHAR(50) NOT NULL,
    invoice_date DATE NOT NULL,
    due_date DATE NULL,

    reference_number VARCHAR(100) NULL,
    invoice_description VARCHAR(255) NULL,

    subtotal DECIMAL(15,2) NOT NULL DEFAULT 0.00,
    vat_amount DECIMAL(15,2) NOT NULL DEFAULT 0.00,
    total_amount DECIMAL(15,2) NOT NULL DEFAULT 0.00,

    invoice_status ENUM('draft','posted','cancelled')
        NOT NULL DEFAULT 'draft',

    created_by_user_id INT NULL,

    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        ON UPDATE CURRENT_TIMESTAMP,

    PRIMARY KEY (sales_invoice_id),

    UNIQUE KEY uq_sales_invoice_company_number (
        company_id,
        invoice_number
    ),

    KEY idx_sales_invoice_customer (
        company_id,
        customer_id
    ),

    KEY idx_sales_invoice_transaction (
        customer_transaction_id
    ),

    KEY idx_sales_invoice_journal (
        journal_entry_id
    ),

    CONSTRAINT fk_sales_invoice_customer
        FOREIGN KEY (company_id, customer_id)
        REFERENCES customers (company_id, customer_id),

    CONSTRAINT fk_sales_invoice_transaction
        FOREIGN KEY (customer_transaction_id)
        REFERENCES customer_transactions (customer_transaction_id),

    CONSTRAINT fk_sales_invoice_journal
        FOREIGN KEY (journal_entry_id)
        REFERENCES journal_entries (journal_entry_id),

    CONSTRAINT fk_sales_invoice_created_by
        FOREIGN KEY (created_by_user_id)
        REFERENCES users (user_id)
);

-- 31. SALES INVOICE LINES
-- stores the individual goods or services on each invoice.

CREATE TABLE IF NOT EXISTS sales_invoice_lines (
    sales_invoice_line_id INT NOT NULL AUTO_INCREMENT,
    sales_invoice_id INT NOT NULL,
    company_id INT NOT NULL,

    line_description VARCHAR(255) NOT NULL,
    quantity DECIMAL(15,4) NOT NULL DEFAULT 1.0000,
    unit_price DECIMAL(15,2) NOT NULL DEFAULT 0.00,

    vat_rate DECIMAL(5,2) NOT NULL DEFAULT 0.00,
    line_subtotal DECIMAL(15,2) NOT NULL DEFAULT 0.00,
    vat_amount DECIMAL(15,2) NOT NULL DEFAULT 0.00,
    line_total DECIMAL(15,2) NOT NULL DEFAULT 0.00,

    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        ON UPDATE CURRENT_TIMESTAMP,

    PRIMARY KEY (sales_invoice_line_id),

    KEY idx_sales_invoice_lines_invoice (
        sales_invoice_id
    ),

    CONSTRAINT fk_sales_invoice_lines_invoice
        FOREIGN KEY (sales_invoice_id)
        REFERENCES sales_invoices (sales_invoice_id)
        ON DELETE CASCADE,

    CONSTRAINT fk_sales_invoice_lines_company
        FOREIGN KEY (company_id)
        REFERENCES companies (company_id)
);

-- ============================================================
-- KCOMMERCIAL FINANCE DATABASE
-- ============================================================

CREATE DATABASE IF NOT EXISTS KCommercial_Finace;
USE KCommercial_Finace;

-- ============================================================
-- 1. USERS TABLE
-- Stores all registered platform users
-- ============================================================

CREATE TABLE IF NOT EXISTS users (
    user_id INT AUTO_INCREMENT PRIMARY KEY,
    first_name VARCHAR(100) NOT NULL,
    last_name VARCHAR(100) NOT NULL,
    email VARCHAR(150) NOT NULL UNIQUE,
    phone_number VARCHAR(20),
    identity_type ENUM('SA_ID', 'PASSPORT'),
    identity_number VARCHAR(30) UNIQUE,
    password_hash VARCHAR(255) NOT NULL,

    account_status ENUM(
        'active',
        'inactive',
        'suspended'
    ) DEFAULT 'active',

    terms_accepted_at DATETIME,
    privacy_accepted_at DATETIME,

    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        ON UPDATE CURRENT_TIMESTAMP
) ENGINE=InnoDB;


-- ============================================================
-- 2. ROLES TABLE
-- Stores the different system roles
-- ============================================================

CREATE TABLE IF NOT EXISTS roles (
    role_id INT AUTO_INCREMENT PRIMARY KEY,
    role_name VARCHAR(100) NOT NULL UNIQUE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB;


-- ============================================================
-- 3. USER ROLES TABLE
-- Stores a user's general account type
-- ============================================================

CREATE TABLE IF NOT EXISTS user_roles (
    userrole_id INT AUTO_INCREMENT PRIMARY KEY,
    user_id INT NOT NULL,
    role_id INT NOT NULL,

    assigned_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT fk_user_roles_user
        FOREIGN KEY (user_id)
        REFERENCES users(user_id)
        ON DELETE CASCADE,

    CONSTRAINT fk_user_roles_role
        FOREIGN KEY (role_id)
        REFERENCES roles(role_id),

    UNIQUE (user_id, role_id)
) ENGINE=InnoDB;


-- ============================================================
-- 4. COMPANIES TABLE
-- Stores registered business information
-- ============================================================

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
    postal_address TEXT,

    website VARCHAR(255),

    income_tax_number VARCHAR(100),
    vat_registered ENUM('Yes', 'No'),
    vat_number VARCHAR(100),
    paye_number VARCHAR(100),
    uif_number VARCHAR(100),
    sdl_number VARCHAR(100),

    number_of_employees INT DEFAULT 0,
    business_start_date DATE,
    financial_year_end_month VARCHAR(20),
    payroll_required VARCHAR(10),

    company_status ENUM(
        'active',
        'inactive',
        'suspended'
    ) DEFAULT 'active',

    created_by_user_id INT NOT NULL,

    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        ON UPDATE CURRENT_TIMESTAMP,

    CONSTRAINT fk_companies_created_by
        FOREIGN KEY (created_by_user_id)
        REFERENCES users(user_id)
) ENGINE=InnoDB;


-- ============================================================
-- 5. COMPANY USERS TABLE
-- Connects users to companies
-- A user can belong to multiple companies
-- ============================================================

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

    CONSTRAINT fk_company_users_user
        FOREIGN KEY (user_id)
        REFERENCES users(user_id)
        ON DELETE CASCADE,

    CONSTRAINT fk_company_users_company
        FOREIGN KEY (company_id)
        REFERENCES companies(company_id)
        ON DELETE CASCADE,

    CONSTRAINT fk_company_users_invited_by
        FOREIGN KEY (invited_by_user_id)
        REFERENCES users(user_id),

    UNIQUE KEY unique_user_company (user_id, company_id)
) ENGINE=InnoDB;


-- ============================================================
-- 6. USER COMPANY ROLES TABLE
-- Assigns roles to users within particular companies
-- ============================================================

CREATE TABLE IF NOT EXISTS user_company_roles (
    user_company_role_id INT AUTO_INCREMENT PRIMARY KEY,

    user_id INT NOT NULL,
    company_id INT NOT NULL,
    role_id INT NOT NULL,

    assigned_by_user_id INT,

    assigned_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT fk_user_company_roles_membership
        FOREIGN KEY (user_id, company_id)
        REFERENCES company_users(user_id, company_id)
        ON DELETE CASCADE,

    CONSTRAINT fk_user_company_roles_role
        FOREIGN KEY (role_id)
        REFERENCES roles(role_id),

    CONSTRAINT fk_user_company_roles_assigned_by
        FOREIGN KEY (assigned_by_user_id)
        REFERENCES users(user_id),

    UNIQUE KEY unique_user_company_role
        (user_id, company_id, role_id)
) ENGINE=InnoDB;


-- ============================================================
-- 7. PERMISSIONS TABLE
-- Stores individual system permissions
-- ============================================================

CREATE TABLE IF NOT EXISTS permissions (
    permission_id INT AUTO_INCREMENT PRIMARY KEY,

    permission_name VARCHAR(150) NOT NULL UNIQUE,
    description VARCHAR(255),

    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB;


-- ============================================================
-- 8. ROLE PERMISSIONS TABLE
-- Connects roles to their allowed permissions
-- ============================================================

CREATE TABLE IF NOT EXISTS role_permissions (
    role_permission_id INT AUTO_INCREMENT PRIMARY KEY,

    role_id INT NOT NULL,
    permission_id INT NOT NULL,

    CONSTRAINT fk_role_permissions_role
        FOREIGN KEY (role_id)
        REFERENCES roles(role_id)
        ON DELETE CASCADE,

    CONSTRAINT fk_role_permissions_permission
        FOREIGN KEY (permission_id)
        REFERENCES permissions(permission_id)
        ON DELETE CASCADE,

    UNIQUE KEY unique_role_permission (role_id, permission_id)
) ENGINE=InnoDB;


-- ============================================================
-- 9. EMPLOYEE INVITATIONS TABLE
-- Manages invitations sent by company administrators
-- ============================================================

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

    CONSTRAINT fk_invitations_company
        FOREIGN KEY (company_id)
        REFERENCES companies(company_id)
        ON DELETE CASCADE,

    CONSTRAINT fk_invitations_user
        FOREIGN KEY (invited_by_user_id)
        REFERENCES users(user_id)
) ENGINE=InnoDB;


-- ============================================================
-- 10. AUDIT LOGS TABLE
-- Records important activities on the platform
-- ============================================================

CREATE TABLE IF NOT EXISTS audit_logs (
    audit_id BIGINT AUTO_INCREMENT PRIMARY KEY,

    user_id INT,
    company_id INT,

    action VARCHAR(150) NOT NULL,
    description TEXT,

    ip_address VARCHAR(45),

    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT fk_audit_user
        FOREIGN KEY (user_id)
        REFERENCES users(user_id)
        ON DELETE SET NULL,

    CONSTRAINT fk_audit_company
        FOREIGN KEY (company_id)
        REFERENCES companies(company_id)
        ON DELETE SET NULL
) ENGINE=InnoDB;


-- ============================================================
-- 11. ACCOUNTANT PROFILE TABLES
-- ============================================================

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
    terms_accepted_at DATETIME,
    privacy_accepted_at DATETIME,

    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        ON UPDATE CURRENT_TIMESTAMP,

    CONSTRAINT fk_accountant_profile_user
        FOREIGN KEY (user_id)
        REFERENCES users(user_id)
        ON DELETE CASCADE
) ENGINE=InnoDB;


CREATE TABLE IF NOT EXISTS accountant_services (
    accountant_service_id INT AUTO_INCREMENT PRIMARY KEY,

    user_id INT NOT NULL,
    service_name VARCHAR(150) NOT NULL,

    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT fk_accountant_services_user
        FOREIGN KEY (user_id)
        REFERENCES users(user_id)
        ON DELETE CASCADE,

    UNIQUE KEY unique_accountant_service (user_id, service_name)
) ENGINE=InnoDB;


-- ============================================================
-- 12. INDIVIDUAL TAXPAYER TABLES
-- ============================================================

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
) ENGINE=InnoDB;


CREATE TABLE IF NOT EXISTS taxpayer_income_sources (
    income_source_id INT AUTO_INCREMENT PRIMARY KEY,

    user_id INT NOT NULL,
    income_source VARCHAR(50) NOT NULL,

    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT fk_income_source_user
        FOREIGN KEY (user_id)
        REFERENCES users(user_id)
        ON DELETE CASCADE,

    UNIQUE KEY unique_user_income_source (user_id, income_source)
) ENGINE=InnoDB;


CREATE TABLE IF NOT EXISTS taxpayer_services (
    taxpayer_service_id INT AUTO_INCREMENT PRIMARY KEY,

    user_id INT NOT NULL,
    service_name VARCHAR(100) NOT NULL,

    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT fk_taxpayer_service_user
        FOREIGN KEY (user_id)
        REFERENCES users(user_id)
        ON DELETE CASCADE,

    UNIQUE KEY unique_taxpayer_service (user_id, service_name)
) ENGINE=InnoDB;


-- ============================================================
-- 13. SERVICE PROVIDER TABLES
-- ============================================================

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
) ENGINE=InnoDB;


-- ============================================================
-- 14. NOTIFICATIONS TABLE
-- Stores notifications for different users
-- ============================================================

CREATE TABLE IF NOT EXISTS notifications (
    notification_id INT AUTO_INCREMENT PRIMARY KEY,

    user_id INT NOT NULL,
    company_id INT NULL,

    title VARCHAR(150) NOT NULL,
    message TEXT NOT NULL,

    is_read BOOLEAN DEFAULT FALSE,

    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT fk_notifications_user
        FOREIGN KEY (user_id)
        REFERENCES users(user_id)
        ON DELETE CASCADE,

    CONSTRAINT fk_notifications_company
        FOREIGN KEY (company_id)
        REFERENCES companies(company_id)
        ON DELETE SET NULL
) ENGINE=InnoDB;


-- ============================================================
-- 15. ACCOUNTS TABLE
-- Stores accounts belonging to each business
-- ============================================================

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

    account_status ENUM(
        'active',
        'inactive'
    ) DEFAULT 'active',

    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        ON UPDATE CURRENT_TIMESTAMP,

    CONSTRAINT fk_accounts_company
        FOREIGN KEY (company_id)
        REFERENCES companies(company_id)
        ON DELETE CASCADE,

    UNIQUE KEY unique_company_account_code
        (company_id, account_code),

    UNIQUE KEY unique_company_account_name
        (company_id, account_name)
) ENGINE=InnoDB;


-- ============================================================
-- 16. JOURNAL ENTRIES TABLE
-- Records the main details of accounting transactions
-- ============================================================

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
        REFERENCES companies(company_id)
        ON DELETE CASCADE,

    CONSTRAINT fk_journal_user
        FOREIGN KEY (created_by_user_id)
        REFERENCES users(user_id)
        ON DELETE SET NULL,

    UNIQUE KEY unique_company_entry_number
        (company_id, entry_number),

    INDEX idx_journal_company_date (company_id, entry_date),
    INDEX idx_journal_status (entry_status)
) ENGINE=InnoDB;


-- ============================================================
-- 17. JOURNAL LINES TABLE
-- Stores debit and credit amounts for each transaction
-- ============================================================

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
        REFERENCES journal_entries(journal_entry_id)
        ON DELETE CASCADE,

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
) ENGINE=InnoDB;


-- ============================================================
-- 18. TASKS TABLE
-- Stores business tasks and reminders
-- ============================================================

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
        REFERENCES companies(company_id)
        ON DELETE CASCADE,

    CONSTRAINT fk_tasks_assigned_user
        FOREIGN KEY (assigned_to_user_id)
        REFERENCES users(user_id)
        ON DELETE SET NULL,

    CONSTRAINT fk_tasks_created_user
        FOREIGN KEY (created_by_user_id)
        REFERENCES users(user_id)
        ON DELETE SET NULL,

    INDEX idx_tasks_company (company_id),
    INDEX idx_tasks_due_date (due_date),
    INDEX idx_tasks_status (task_status)
) ENGINE=InnoDB;


-- ============================================================
-- DEFAULT SYSTEM ROLES
-- ============================================================

INSERT IGNORE INTO roles (role_name)
VALUES
    ('Business Owner'),
    ('Accountant / Bookkeeper'),
    ('Individual Taxpayer'),
    ('Service Provider');


-- ============================================================
-- END OF DATABASE SETUP
-- ============================================================

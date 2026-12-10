USE KCommercial_Finance_Test;

-- Run in the selected KCF database.
CREATE TABLE IF NOT EXISTS suppliers (
    supplier_id INT AUTO_INCREMENT PRIMARY KEY,
    company_id INT NOT NULL,
    supplier_name VARCHAR(150) NOT NULL,
    email VARCHAR(150) NULL,
    phone VARCHAR(40) NULL,
    supplier_status ENUM('active', 'inactive') NOT NULL DEFAULT 'active',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uq_supplier_company_id (company_id, supplier_id),
    UNIQUE KEY uq_supplier_company_name (company_id, supplier_name),
    CONSTRAINT fk_supplier_company FOREIGN KEY (company_id) REFERENCES companies(company_id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS supplier_bills (
    supplier_bill_id INT AUTO_INCREMENT PRIMARY KEY,
    company_id INT NOT NULL,
    supplier_id INT NOT NULL,
    invoice_reference VARCHAR(100) NOT NULL,
    bill_date DATE NOT NULL,
    due_date DATE NULL,
    description VARCHAR(255) NOT NULL,
    amount DECIMAL(15,2) NOT NULL,
    journal_entry_id INT NOT NULL,
    created_by_user_id INT NOT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uq_supplier_bill_reference (company_id, supplier_id, invoice_reference),
    UNIQUE KEY uq_supplier_bill_journal (company_id, journal_entry_id),
    CONSTRAINT chk_supplier_bill_amount CHECK (amount > 0),
    CONSTRAINT fk_supplier_bill_supplier FOREIGN KEY (company_id, supplier_id)
        REFERENCES suppliers(company_id, supplier_id),
    CONSTRAINT fk_supplier_bill_journal FOREIGN KEY (company_id, journal_entry_id)
        REFERENCES journal_entries(company_id, journal_entry_id),
    CONSTRAINT fk_supplier_bill_user FOREIGN KEY (created_by_user_id) REFERENCES users(user_id)
) ENGINE=InnoDB;

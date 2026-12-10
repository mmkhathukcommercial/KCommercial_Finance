-- Run once in the KCF database after 004_supplier_credit_notes.sql.
ALTER TABLE supplier_bills
    ADD COLUMN vat_amount DECIMAL(15,2) NOT NULL DEFAULT 0.00,
    ADD CONSTRAINT chk_supplier_bill_vat CHECK (vat_amount >= 0 AND vat_amount < amount);

ALTER TABLE supplier_credit_notes
    ADD COLUMN vat_amount DECIMAL(15,2) NOT NULL DEFAULT 0.00,
    ADD CONSTRAINT chk_supplier_credit_vat CHECK (vat_amount >= 0 AND vat_amount < amount);

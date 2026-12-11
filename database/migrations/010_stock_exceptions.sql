-- Run once after migration 009 in the application schema.
-- The new index also supports the existing (company_id, purchase_order_id) foreign key.
ALTER TABLE stock_movements
    ADD COLUMN operation_reference VARCHAR(50) NULL,
    ADD UNIQUE KEY uq_stock_order_operation (company_id, purchase_order_id, operation_reference);

ALTER TABLE stock_movements
    DROP INDEX uq_stock_move_purchase,
    DROP CHECK chk_stock_move_source,
    ADD CONSTRAINT chk_stock_move_source CHECK (
        (purchase_order_id IS NOT NULL AND sales_invoice_line_id IS NULL AND (
            (quantity_change > 0 AND value_change > 0)
            OR (quantity_change < 0 AND value_change < 0 AND operation_reference IS NOT NULL)
            OR (quantity_change = 0 AND value_change <> 0 AND operation_reference IS NOT NULL)
        ))
        OR (purchase_order_id IS NULL AND sales_invoice_line_id IS NOT NULL
            AND quantity_change < 0 AND value_change < 0 AND operation_reference IS NULL)
    );

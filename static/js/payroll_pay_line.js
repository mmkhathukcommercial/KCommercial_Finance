const employeeSelect = document.getElementById('employee_id');

if (employeeSelect) {
    const extraPay = document.getElementById('extra_pay');
    const manualDeductions = document.getElementById('manual_deductions');
    const unpaidLeave = document.getElementById('unpaid_leave_amount');
    const saveButton = document.getElementById('save-pay-line');

    function loadPayLine() {
        const selected = employeeSelect.selectedOptions[0];
        extraPay.value = selected?.dataset.extraPay ?? '';
        manualDeductions.value = selected?.dataset.manualDeductions ?? '';
        unpaidLeave.value = selected?.dataset.unpaidLeaveAmount ?? '';
        saveButton.disabled = !employeeSelect.value;
    }

    employeeSelect.addEventListener('change', loadPayLine);
    loadPayLine();
}

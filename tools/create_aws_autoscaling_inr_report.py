from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "docs" / "reports" / "aws-autoscaling" / "aws_autoscaling_cost_report_inr.xlsx"

NAVY = "17365D"
BLUE = "2F75B5"
LIGHT_BLUE = "DDEBF7"
GREEN = "E2F0D9"
AMBER = "FFF2CC"
RED = "FCE4D6"
GRAY = "F2F2F2"
WHITE = "FFFFFF"
THIN = Side(style="thin", color="D9E1F2")


def indian_currency(value):
    number = str(int(round(value)))
    if len(number) <= 3:
        return f"₹{number}"
    last_three = number[-3:]
    remaining = number[:-3]
    groups = []
    while remaining:
        groups.append(remaining[-2:])
        remaining = remaining[:-2]
    return "₹" + ",".join(reversed(groups)) + "," + last_three


def make_report():
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    ws = wb.active
    ws.title = "AWS Cost Estimate"
    ws.sheet_view.showGridLines = False

    ws.merge_cells("A1:G1")
    ws["A1"] = "AWS Auto Scaling Cost Estimate — INR"
    ws["A1"].font = Font(size=20, bold=True, color=WHITE)
    ws["A1"].fill = PatternFill("solid", fgColor=NAVY)
    ws["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 34

    ws.merge_cells("A2:G2")
    ws["A2"] = "Base workload scenario | AWS Mumbai (ap-south-1) | Data retained for 1 year"
    ws["A2"].font = Font(size=11, italic=True, color="555555")
    ws["A2"].alignment = Alignment(horizontal="center")
    ws.row_dimensions[2].height = 22

    info = [
        ("A4", "Exchange rate", "B4", "₹86 per USD"),
        ("C4", "Pricing type", "D4", "On-Demand"),
        ("E4", "Scenario", "F4", "Base"),
        ("A5", "Current ASG MaxSize", "B5", "4 instances"),
        ("C5", "Storage lifecycle", "D5", "Archive after 90 days"),
        ("E5", "Amounts", "F5", "Before GST"),
    ]
    for label_cell, label, value_cell, value in info:
        ws[label_cell] = label
        ws[label_cell].font = Font(bold=True, color=NAVY)
        ws[label_cell].fill = PatternFill("solid", fgColor=LIGHT_BLUE)
        ws[value_cell] = value
        ws[value_cell].fill = PatternFill("solid", fgColor=GRAY)
        for cell_ref in [label_cell, value_cell]:
            ws[cell_ref].border = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
            ws[cell_ref].alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

    headers = [
        "Organisations",
        "Estimated Monthly Cost",
        "Estimated Annual Cost",
        "Average EC2 Instances",
        "Required ASG MaxSize",
        "Capacity Status",
        "Recommended Action",
    ]
    for col, header in enumerate(headers, start=1):
        cell = ws.cell(7, col, header)
        cell.font = Font(bold=True, color=WHITE)
        cell.fill = PatternFill("solid", fgColor=BLUE)
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
    ws.row_dimensions[7].height = 42

    # Verified Base scenario from the detailed ap-south-1 model.
    rows = [
        (10, 513.5894748858448, 1, 2, "Within current limit", "No Auto Scaling limit change required"),
        (50, 717.2873744292237, 1, 2, "Within current limit", "No Auto Scaling limit change required"),
        (100, 971.9097488584474, 1, 2, "Within current limit", "No Auto Scaling limit change required"),
        (1000, 5659.358488584476, 7, 11, "Scale required", "Increase ASG MaxSize from 4 to at least 11"),
        (10000, 49601.93300913242, 67, 101, "Architecture review", "Increase MaxSize to 101 and load-test RDS, Redis, MSK and ML"),
    ]
    exchange_rate = 86
    for row_index, (orgs, monthly_usd, avg_instances, max_size, status, action) in enumerate(rows, start=8):
        monthly_inr = monthly_usd * exchange_rate
        annual_inr = monthly_inr * 12
        values = [
            f"{orgs:,}",
            indian_currency(monthly_inr),
            indian_currency(annual_inr),
            avg_instances,
            max_size,
            status,
            action,
        ]
        for col, value in enumerate(values, start=1):
            cell = ws.cell(row_index, col, value)
            cell.border = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
            cell.alignment = Alignment(
                horizontal="left" if col == 7 else "center",
                vertical="center",
                wrap_text=True,
            )
            if row_index % 2 == 0:
                cell.fill = PatternFill("solid", fgColor="F7FAFC")
        status_fill = GREEN if max_size <= 4 else AMBER if orgs < 10000 else RED
        ws.cell(row_index, 6).fill = PatternFill("solid", fgColor=status_fill)
        ws.cell(row_index, 6).font = Font(bold=True, color=NAVY)
        ws.cell(row_index, 2).font = Font(bold=True, color=NAVY)
        ws.cell(row_index, 3).font = Font(bold=True, color=NAVY)
        ws.row_dimensions[row_index].height = 40

    ws.merge_cells("A15:G15")
    ws["A15"] = "How to read this report"
    ws["A15"].font = Font(bold=True, color=WHITE)
    ws["A15"].fill = PatternFill("solid", fgColor=NAVY)
    ws["A15"].alignment = Alignment(horizontal="left")

    notes = [
        "Monthly cost is the estimated total AWS bill for that organisation level—not the price per organisation.",
        "Annual cost is the monthly estimate multiplied by 12.",
        "The estimate includes EC2/EBS, ALB, NAT, public IPv4, RDS, Redis, MSK, S3 storage and transfer, SES, Secrets Manager, ECR and CloudWatch allowances.",
        "The 1,000 and 10,000 organisation cases exceed the current CloudFormation ASG MaxSize of 4.",
        "Instance capacity is a planning assumption. Run API, worker and face-processing load tests before final deployment.",
        "GST, AWS Support, Savings Plans, Reserved Instances and negotiated discounts are excluded.",
    ]
    for row_index, note in enumerate(notes, start=16):
        ws.merge_cells(start_row=row_index, start_column=1, end_row=row_index, end_column=7)
        ws.cell(row_index, 1, "• " + note)
        ws.cell(row_index, 1).alignment = Alignment(wrap_text=True, vertical="center")
        ws.cell(row_index, 1).font = Font(size=10, color="555555")
        ws.row_dimensions[row_index].height = 30

    ws.merge_cells("A23:G23")
    ws["A23"] = "Planning estimate verified against AWS Mumbai public pricing inputs on 21 August 2026. Prices can change; confirm in AWS Pricing Calculator before purchase."
    ws["A23"].font = Font(size=9, italic=True, color="777777")
    ws["A23"].alignment = Alignment(horizontal="center", wrap_text=True)
    ws.row_dimensions[23].height = 28

    widths = {"A": 16, "B": 23, "C": 23, "D": 20, "E": 21, "F": 22, "G": 52}
    for column, width in widths.items():
        ws.column_dimensions[column].width = width

    ws.freeze_panes = "A8"
    ws.auto_filter.ref = "A7:G12"
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 1
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_area = "A1:G23"

    wb.save(OUTPUT)

    # Reload and save once to normalize the package for Google Sheets import.
    normalized = load_workbook(OUTPUT)
    normalized.save(OUTPUT)
    return OUTPUT


if __name__ == "__main__":
    print(make_report())

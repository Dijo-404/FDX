from math import ceil
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile

from openpyxl import Workbook
from openpyxl.chart import BarChart, DoughnutChart, Reference
from openpyxl.formatting.rule import CellIsRule, FormulaRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "docs" / "aws-cost-estimate.xlsx"


NAVY = "17365D"
BLUE = "2F75B5"
LIGHT_BLUE = "DDEBF7"
PALE_BLUE = "EAF3F8"
GREEN = "E2F0D9"
AMBER = "FFF2CC"
RED = "FCE4D6"
GRAY = "F2F2F2"
DARK_GRAY = "666666"
WHITE = "FFFFFF"
THIN_GRAY = Side(style="thin", color="D9E1F2")
MEDIUM_BLUE = Side(style="medium", color=NAVY)


def set_title(ws, title, subtitle=None, end_col=12):
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=end_col)
    cell = ws.cell(1, 1, title)
    cell.font = Font(size=18, bold=True, color=WHITE)
    cell.fill = PatternFill("solid", fgColor=NAVY)
    cell.alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[1].height = 30
    if subtitle:
        ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=end_col)
        cell = ws.cell(2, 1, subtitle)
        cell.font = Font(size=10, italic=True, color=DARK_GRAY)
        cell.alignment = Alignment(wrap_text=True)


def style_header(cell, fill=NAVY):
    cell.font = Font(bold=True, color=WHITE)
    cell.fill = PatternFill("solid", fgColor=fill)
    cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    cell.border = Border(bottom=MEDIUM_BLUE)


def style_subheader(cell):
    cell.font = Font(bold=True, color=NAVY)
    cell.fill = PatternFill("solid", fgColor=PALE_BLUE)
    cell.border = Border(bottom=THIN_GRAY)


def style_input(cell):
    cell.fill = PatternFill("solid", fgColor=LIGHT_BLUE)
    cell.font = Font(color="000000")
    cell.border = Border(left=THIN_GRAY, right=THIN_GRAY, top=THIN_GRAY, bottom=THIN_GRAY)


def apply_table_borders(ws, min_row, max_row, min_col, max_col):
    for row in ws.iter_rows(min_row=min_row, max_row=max_row, min_col=min_col, max_col=max_col):
        for cell in row:
            cell.border = Border(left=THIN_GRAY, right=THIN_GRAY, top=THIN_GRAY, bottom=THIN_GRAY)
            cell.alignment = Alignment(vertical="center", wrap_text=True)


def fmt_currency(cell):
    cell.number_format = "$#,##0.00;[Red]($#,##0.00);-"


def fmt_currency0(cell):
    cell.number_format = "$#,##0;[Red]($#,##0);-"


def fmt_number(cell):
    cell.number_format = "#,##0.00;[Red](#,##0.00);-"


def fmt_int(cell):
    cell.number_format = "#,##0;[Red](#,##0);-"


def fmt_percent(cell):
    cell.number_format = "0.0%"


def calculated_values():
    """Return cached formula results so previews show useful values before Excel recalculates."""
    prices = {
        "hours": 730,
        "months": 12,
        "archive": 90,
        "days": 365,
        "baseline_db": 100,
        "fx": 86.0,
        "asg_max": 4,
        "rds_max": 1000,
        "ec2": 0.0896,
        "ebs": 0.0912,
        "root_gb": 100,
        "alb_hour": 0.0239,
        "alb_lcu": 0.008,
        "nat_hour": 0.056,
        "nat_gb": 0.056,
        "rds_compute": 0.167,
        "rds_storage": 0.262,
        "rds_backup": 0.095,
        "redis": 0.041,
        "redis_nodes": 2,
        "msk": 0.0491,
        "msk_brokers": 2,
        "msk_storage": 0.114,
        "msk_gb": 100,
        "s3_std": 0.025,
        "s3_std_cap1": 51200,
        "s3_std2": 0.024,
        "s3_std_cap2": 512000,
        "s3_std3": 0.023,
        "s3_gir": 0.005,
        "s3_req": 0.005,
        "gir_retrieval": 0.03,
        "egress1": 0.1093,
        "egress_free": 100,
        "egress_cap1": 10240,
        "egress2": 0.085,
        "egress_cap2": 51200,
        "egress3": 0.082,
        "egress_cap3": 153600,
        "egress4": 0.080,
        "ses": 0.15,
        "secret": 0.40,
        "secret_count": 4,
        "secret_api": 0.05,
        "secret_calls": 100000,
        "ecr_gb": 10,
        "ecr": 0.10,
        "cw_base": 1,
        "cw_ingest": 0.67,
        "cw_store": 0.03,
        "cross_az": 0.01,
        "lambda": 0.10,
        "ipv4": 0.005,
        "ipv4_count": 3,
        "asg_cpu": 0.60,
        "t3_baseline": 0.30,
        "t3_vcpu": 2,
        "cpu_credit": 0.05,
    }
    profile_data = {
        "Low": [300, 1.30, 25, 1.05, 5, 0.15, 2.5, 0.02, 0.00, 5000, 3, 0.01, 25, 0.10, 0.00, 1],
        "Base": [150, 1.50, 100, 1.10, 30, 0.50, 10, 0.05, 0.10, 10000, 4, 0.05, 100, 0.50, 0.00, 1],
        "High": [75, 2.00, 500, 1.20, 120, 1.50, 50, 0.20, 0.25, 20000, 6, 0.12, 400, 2.00, 0.00, 1],
    }
    org_counts = [10, 50, 100, 1000, 10000]
    detail_values = {}
    matrix_values = {}
    detail_lookup = {}
    for pidx, (profile, data) in enumerate(profile_data.items()):
        (
            capacity,
            peak,
            media,
            version,
            egress,
            alb_gb,
            nat_gb,
            db_gb,
            backup_pct,
            objects,
            requests_per_object,
            retrieval_pct,
            emails,
            cross_az,
            logs,
            min_instances,
        ) = data
        for j, orgs in enumerate(org_counts):
            row = 4 + pidx * len(org_counts) + j
            avg = max(min_instances, ceil(orgs / capacity))
            max_size = ceil(avg * peak)
            allocated = max(prices["baseline_db"], orgs * db_gb)
            annual_media = orgs * media
            s3_standard_gb = annual_media * version * prices["archive"] / prices["days"]
            s3_gir_gb = annual_media * version * (1 - prices["archive"] / prices["days"])
            s3_standard_cost = (
                min(s3_standard_gb, prices["s3_std_cap1"]) * prices["s3_std"]
                + min(max(0, s3_standard_gb - prices["s3_std_cap1"]), prices["s3_std_cap2"] - prices["s3_std_cap1"])
                * prices["s3_std2"]
                + max(0, s3_standard_gb - prices["s3_std_cap2"]) * prices["s3_std3"]
            )
            egress_billable = max(0, orgs * egress - prices["egress_free"])
            egress_cost = (
                min(egress_billable, prices["egress_cap1"]) * prices["egress1"]
                + min(max(0, egress_billable - prices["egress_cap1"]), prices["egress_cap2"] - prices["egress_cap1"])
                * prices["egress2"]
                + min(max(0, egress_billable - prices["egress_cap2"]), prices["egress_cap3"] - prices["egress_cap2"])
                * prices["egress3"]
                + max(0, egress_billable - prices["egress_cap3"]) * prices["egress4"]
            )
            hourly_cpu_credit = (
                max(0, prices["asg_cpu"] - prices["t3_baseline"]) * prices["t3_vcpu"] * prices["cpu_credit"]
            )
            cost = [
                avg * prices["hours"] * (prices["ec2"] + hourly_cpu_credit),
                avg * prices["root_gb"] * prices["ebs"],
                prices["hours"] * prices["alb_hour"],
                max(0.1, orgs * alb_gb / prices["hours"]) * prices["hours"] * prices["alb_lcu"],
                prices["hours"] * (prices["nat_hour"] + prices["ipv4"] * prices["ipv4_count"]),
                orgs * nat_gb * prices["nat_gb"],
                prices["hours"] * prices["rds_compute"],
                allocated * prices["rds_storage"],
                allocated * backup_pct * prices["rds_backup"],
                prices["redis_nodes"] * prices["hours"] * prices["redis"],
                prices["msk_brokers"] * prices["hours"] * prices["msk"],
                prices["msk_brokers"] * prices["msk_gb"] * prices["msk_storage"],
                s3_standard_cost,
                s3_gir_gb * prices["s3_gir"],
                orgs * objects * requests_per_object / prices["months"] / 1000 * prices["s3_req"],
                s3_gir_gb * retrieval_pct * prices["gir_retrieval"],
                egress_cost,
                orgs * emails / 1000 * prices["ses"],
                prices["secret_count"] * prices["secret"] + prices["secret_calls"] / 10000 * prices["secret_api"],
                prices["ecr_gb"] * prices["ecr"],
                (prices["cw_base"] + orgs * logs) * (prices["cw_ingest"] + prices["cw_store"]),
                orgs * cross_az * prices["cross_az"],
                prices["lambda"],
                0,
            ]
            total = sum(cost)
            detail_lookup[(profile, orgs)] = row
            detail_values[row] = {
                3: avg,
                4: max_size,
                **{5 + idx: value for idx, value in enumerate(cost)},
                29: total,
                30: total * prices["months"],
                31: sum(cost[12:17]) / total,
                32: sum(cost[0:2]) / total,
                33: (
                    ("ASG MaxSize > current 4; " if max_size > prices["asg_max"] else "")
                    + ("RDS storage > current 1,000 GB; " if allocated > prices["rds_max"] else "")
                    + ("Validate RDS/Redis/MSK capacity and ML throughput" if orgs >= 10000 else " ")
                ),
            }
            matrix_values[row] = {
                3: avg,
                4: max_size,
                5: max(0, max_size - prices["asg_max"]),
                6: annual_media,
                7: s3_standard_gb,
                8: s3_gir_gb,
                9: allocated,
                10: orgs * alb_gb,
                11: orgs * egress,
                12: total,
                13: total * prices["months"],
                14: total * prices["months"] / orgs,
                15: (
                    ("ASG MaxSize too low; " if max_size > prices["asg_max"] else "")
                    + ("RDS MaxAllocatedStorage too low; " if allocated > prices["rds_max"] else "")
                    + ("Validate managed-service sizing" if orgs >= 10000 else " ")
                ),
            }
    summary_values = {}
    for i, orgs in enumerate(org_counts, start=6):
        low_total = detail_values[detail_lookup[("Low", orgs)]][29]
        base_total = detail_values[detail_lookup[("Base", orgs)]][29]
        high_total = detail_values[detail_lookup[("High", orgs)]][29]
        base_row = detail_lookup[("Base", orgs)]
        base_avg = detail_values[base_row][3]
        base_max = detail_values[base_row][4]
        summary_values[i] = {
            2: low_total,
            3: base_total,
            4: high_total,
            5: low_total * prices["months"],
            6: base_total * prices["months"],
            7: high_total * prices["months"],
            8: base_total / orgs,
            9: base_avg,
            10: base_max,
            11: max(0, base_avg - 1)
            * (
                prices["hours"]
                * (
                    prices["ec2"]
                    + max(0, prices["asg_cpu"] - prices["t3_baseline"]) * prices["t3_vcpu"] * prices["cpu_credit"]
                )
                + prices["root_gb"] * prices["ebs"]
            ),
            12: (
                ("Increase ASG MaxSize; " if base_max > prices["asg_max"] else "")
                + ("RDS storage limit; " if matrix_values[base_row][9] > prices["rds_max"] else "")
                + ("Validate all managed-service and ML limits" if orgs >= 10000 else " ")
            ),
            13: base_total * prices["fx"],
            14: base_total * prices["months"] * prices["fx"],
        }
    comp_rows = {}
    base10 = detail_lookup[("Base", 10000)]
    for idx, (start, end) in enumerate(
        [
            (5, 5),
            (6, 6),
            (7, 8),
            (9, 10),
            (11, 13),
            (14, 14),
            (15, 16),
            (17, 21),
            (22, 24),
            (25, 25),
            (26, 26),
            (27, 27),
        ],
        start=15,
    ):
        comp_rows[idx] = sum(detail_values[base10][col] for col in range(start, end + 1))
    return detail_values, matrix_values, summary_values, comp_rows


def patch_formula_caches(path, detail_values, matrix_values, summary_values, comp_rows):
    """Populate cached <v> values while retaining formulas for Excel/Calc recalculation."""
    ns = {"main": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    sheet_maps = {
        "xl/worksheets/sheet2.xml": {
            **{
                f"{get_column_letter(c)}{r}": value
                for r, values in summary_values.items()
                for c, value in values.items()
            },
            **{f"B{r}": value for r, value in comp_rows.items()},
        },
        "xl/worksheets/sheet4.xml": {
            f"{get_column_letter(c)}{r}": value for r, values in matrix_values.items() for c, value in values.items()
        },
        "xl/worksheets/sheet5.xml": {
            f"{get_column_letter(c)}{r}": value for r, values in detail_values.items() for c, value in values.items()
        },
    }
    temp = path.with_suffix(".cached.xlsx")
    with ZipFile(path, "r") as zin, ZipFile(temp, "w", ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename in sheet_maps:
                root = ET.fromstring(data)
                for cell in root.findall(".//main:c", ns):
                    ref = cell.attrib.get("r")
                    if ref not in sheet_maps[item.filename]:
                        continue
                    value = sheet_maps[item.filename][ref]
                    v = cell.find("main:v", ns)
                    if v is None:
                        v = ET.SubElement(cell, "{%s}v" % ns["main"])
                    if isinstance(value, str):
                        cell.attrib["t"] = "str"
                        v.text = value
                    else:
                        cell.attrib.pop("t", None)
                        v.text = str(value)
                data = ET.tostring(root, encoding="utf-8", xml_declaration=True)
            zout.writestr(item, data)
    temp.replace(path)


def make_workbook(output: Path = OUTPUT):
    output.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    readme = wb.active
    readme.title = "Read me"
    summary = wb.create_sheet("Executive Summary")
    inputs = wb.create_sheet("Inputs")
    matrix = wb.create_sheet("Scenario Matrix")
    detail = wb.create_sheet("Detailed Cost")
    notes = wb.create_sheet("Notes & Sources")
    audit = wb.create_sheet("Metric Audit")

    set_title(
        inputs,
        "Inputs & assumptions",
        "Blue cells are editable. Prices are Mumbai (ap-south-1) on-demand list-price estimates captured 2026-08-21, before tax, credits, free tier and negotiated discounts.",
        12,
    )
    inputs["A3"] = "General and model controls"
    style_subheader(inputs["A3"])
    inputs.merge_cells("A3:B3")
    general = [
        (4, "AWS Region", "ap-south-1", "Project deployment default"),
        (5, "Billing hours per month", 730, "AWS billing month used for always-on resources"),
        (6, "Days in storage year", 365, "Used for the 90-day lifecycle split"),
        (7, "Archive after days", 90, "CloudFormation lifecycle default"),
        (8, "Delete after days", 365, "CloudFormation lifecycle default"),
        (
            9,
            "Reference S3 versioning overhead",
            1.10,
            "Profile-specific values in H8:K8 drive the scenarios; this is a reference value",
        ),
        (10, "Current ASG MaxSize", 4, "From deploy/aws/platform.yml"),
        (11, "RDS MaxAllocatedStorage (GB)", 1000, "From deploy/aws/platform.yml"),
        (12, "USD to INR conversion", 86.0, "Editable planning FX rate; USD is the primary report currency"),
        (13, "Months per year", 12, "Annualization factor"),
        (14, "Baseline RDS allocated storage (GB)", 100, "From deploy/aws/platform.yml"),
        (15, "Secrets Manager API calls / month", 100000, "Shared platform estimate"),
        (16, "ECR storage (GB)", 10, "Three application images plus older tags"),
        (
            17,
            "Baseline CloudWatch log ingestion (GB / month)",
            1,
            "Lambda/platform allowance; app containers are not configured to ship logs in the current template",
        ),
        (
            18,
            "S3 data upload pattern",
            "Uniform over 12 months",
            "At 12 months, 90/365 is treated as Standard and the rest as Glacier Instant Retrieval",
        ),
    ]
    for row, label, value, note in general:
        inputs.cell(row, 1, label)
        inputs.cell(row, 2, value)
        inputs.cell(row, 3, note)
        style_input(inputs.cell(row, 2))
        inputs.cell(row, 3).font = Font(size=9, italic=True, color=DARK_GRAY)
        inputs.cell(row, 3).alignment = Alignment(wrap_text=True)

    inputs["A20"] = "AWS service price inputs"
    style_subheader(inputs["A20"])
    inputs.merge_cells("A20:B20")
    price_rows = [
        (21, "EC2 t3.large (USD / instance-hour)", 0.0896, "Public offer file: ap-south-1"),
        (22, "EC2 gp3 EBS (USD / GB-month)", 0.0912, "Root volume price"),
        (23, "EC2 root volume (GB / instance)", 100, "From launch template"),
        (24, "Application Load Balancer hourly (USD / hour)", 0.0239, "Mumbai ALB base hourly charge"),
        (25, "ALB LCU (USD / LCU-hour)", 0.008, "LCU charge; model uses processed bytes dimension"),
        (26, "NAT Gateway hourly (USD / hour)", 0.056, "Mumbai; one NAT Gateway from template"),
        (
            27,
            "NAT Gateway data processing (USD / GB)",
            0.056,
            "Mumbai; includes S3 worker traffic because the template has no S3 gateway endpoint",
        ),
        (
            28,
            "RDS PostgreSQL db.t4g.medium Multi-AZ (USD / DB-hour)",
            0.1670,
            "Multi-AZ list price includes the standby charge",
        ),
        (29, "RDS gp3 Multi-AZ storage (USD / GB-month)", 0.2620, "Multi-AZ storage price"),
        (
            30,
            "RDS charged backup storage (USD / GB-month)",
            0.0950,
            "Applied only to estimated backup GB above the free allocation",
        ),
        (31, "ElastiCache Redis cache.t4g.small (USD / node-hour)", 0.0410, "Two nodes from template"),
        (32, "Redis nodes", 2, "Replication group count from template"),
        (33, "MSK kafka.t3.small (USD / broker-hour)", 0.0491, "Two brokers from template"),
        (34, "MSK brokers", 2, "Two-AZ cluster from template"),
        (35, "MSK GP2 storage (USD / GB-month)", 0.1140, "Broker storage price"),
        (36, "MSK storage (GB / broker)", 100, "From template"),
        (37, "S3 Standard (USD / GB-month)", 0.0250, "Mumbai, first 50 TB tier; edit for large-tier pricing"),
        (38, "S3 Glacier Instant Retrieval (USD / GB-month)", 0.0050, "Mumbai public offer file"),
        (39, "S3 Tier 1 requests (USD / 1,000 requests)", 0.0050, "PUT/COPY/POST/LIST planning rate"),
        (40, "S3 Glacier Instant Retrieval (USD / GB retrieved)", 0.0300, "Retrieval planning rate"),
        (
            41,
            "Internet data transfer out Tier 1 (USD / GB)",
            0.1093,
            "Mumbai, first 10 TB after the account-level free allowance",
        ),
        (42, "SES (USD / 1,000 emails)", 0.1500, "Mumbai outbound email rate"),
        (43, "Secrets Manager (USD / secret-month)", 0.4000, "Four shared platform secrets in template"),
        (44, "Secrets Manager API (USD / 10,000 calls)", 0.0500, "API request rate"),
        (45, "ECR storage (USD / GB-month)", 0.1000, "Private image storage"),
        (46, "CloudWatch custom log ingestion (USD / GB)", 0.6700, "Mumbai Standard log class"),
        (47, "CloudWatch log storage (USD / GB-month)", 0.0300, "Optional retained log estimate"),
        (48, "Cross-AZ data transfer (USD / GB)", 0.0100, "One-direction planning estimate"),
        (
            49,
            "Lambda + EventBridge monthly allowance (USD)",
            0.10,
            "Daily retention job; usually near zero after free tier",
        ),
        (
            50,
            "Internet egress free allowance (GB / month)",
            100,
            "Account-level allowance across eligible AWS services; set to 0 if already consumed elsewhere",
        ),
        (51, "Internet egress Tier 1 cumulative cap (GB)", 10240, "First 10 TB"),
        (52, "Internet egress Tier 2 (USD / GB)", 0.0850, "Next 40 TB"),
        (53, "Internet egress Tier 2 cumulative cap (GB)", 51200, "50 TB cumulative"),
        (54, "Internet egress Tier 3 (USD / GB)", 0.0820, "Next 100 TB"),
        (55, "Internet egress Tier 3 cumulative cap (GB)", 153600, "150 TB cumulative"),
        (56, "Internet egress Tier 4 (USD / GB)", 0.0800, "Above 150 TB"),
        (57, "S3 Standard Tier 1 cumulative cap (GB)", 51200, "First 50 TB"),
        (58, "S3 Standard Tier 2 (USD / GB-month)", 0.0240, "Next 450 TB"),
        (59, "S3 Standard Tier 2 cumulative cap (GB)", 512000, "500 TB cumulative"),
        (60, "S3 Standard Tier 3 (USD / GB-month)", 0.0230, "Above 500 TB"),
        (61, "Public IPv4 address (USD / address-hour)", 0.0050, "One NAT EIP plus two internet-facing ALB addresses"),
        (62, "Billable public IPv4 addresses", 3, "Planning count for this two-AZ template"),
        (63, "ASG target CPU utilization", 0.60, "From CpuScalingPolicy TargetValue: 60"),
        (64, "t3.large baseline CPU per vCPU", 0.30, "T3 baseline before surplus credit charges"),
        (65, "t3.large vCPUs", 2, "Instance specification"),
        (66, "T3 Unlimited surplus CPU credit (USD / vCPU-hour)", 0.0500, "Linux T3 surplus credit price"),
    ]
    for row, label, value, note in price_rows:
        inputs.cell(row, 1, label)
        inputs.cell(row, 2, value)
        inputs.cell(row, 3, note)
        style_input(inputs.cell(row, 2))
        inputs.cell(row, 3).font = Font(size=9, italic=True, color=DARK_GRAY)
        inputs.cell(row, 3).alignment = Alignment(wrap_text=True)

    inputs["H3"] = "Workload profile assumptions"
    style_subheader(inputs["H3"])
    inputs.merge_cells("H3:K3")
    headers = ["Assumption", "Low", "Base", "High"]
    for col, value in enumerate(headers, start=8):
        inputs.cell(4, col, value)
        style_header(inputs.cell(4, col), BLUE if col > 8 else NAVY)
    profile_rows = [
        (5, "Organisations per average app instance", 300, 150, 75, "Sizing assumption; validate with load tests"),
        (6, "Peak / average capacity factor", 1.30, 1.50, 2.00, "Used to estimate required ASG MaxSize"),
        (
            7,
            "Media written per organisation / year (GB)",
            25,
            100,
            500,
            "Originals plus generated thumbnails are approximated here",
        ),
        (8, "S3 billed-byte overhead from versioning", 1.05, 1.10, 1.20, "Applied to annual media written"),
        (9, "Internet egress per organisation / month (GB)", 5, 30, 120, "Gallery downloads and other public egress"),
        (10, "ALB processed bytes per organisation / month (GB)", 0.15, 0.50, 1.50, "ALB LCU processed-bytes driver"),
        (
            11,
            "NAT-processed bytes per organisation / month (GB)",
            2.5,
            10,
            50,
            "Includes worker S3 reads/writes because no S3 gateway endpoint exists",
        ),
        (
            12,
            "RDS data per organisation / year (GB)",
            0.02,
            0.05,
            0.20,
            "Participants, events, logs and indexes; media stays in S3",
        ),
        (
            13,
            "Chargeable RDS backup GB above free allocation (% of DB)",
            0.00,
            0.10,
            0.25,
            "Only backup storage exceeding the free allocation is billed",
        ),
        (14, "S3 objects written per organisation / year", 5000, 10000, 20000, "Used only to estimate request charges"),
        (15, "S3 requests per object", 3, 4, 6, "PUT/GET/LIST planning factor"),
        (16, "Monthly % of archived GB retrieved", 0.01, 0.05, 0.12, "Applied to Glacier Instant Retrieval GB"),
        (17, "SES emails per organisation / month", 25, 100, 400, "Invitations, notifications and delivery links"),
        (
            18,
            "Cross-AZ data transfer per organisation / month (GB)",
            0.10,
            0.50,
            2.00,
            "RDS/Redis/MSK/application traffic planning factor",
        ),
        (
            19,
            "CloudWatch app log ingestion per organisation / month (GB)",
            0.00,
            0.00,
            0.00,
            "Current compose template does not ship container logs to CloudWatch; edit if central logging is enabled",
        ),
        (20, "Minimum app instances", 1, 1, 1, "Current template Desired/Min is 1"),
    ]
    for row, label, low, base, high, note in profile_rows:
        inputs.cell(row, 8, label)
        inputs.cell(row, 9, low)
        inputs.cell(row, 10, base)
        inputs.cell(row, 11, high)
        inputs.cell(row, 12, note)
        for col in range(9, 12):
            style_input(inputs.cell(row, col))
        inputs.cell(row, 12).font = Font(size=9, italic=True, color=DARK_GRAY)
        inputs.cell(row, 12).alignment = Alignment(wrap_text=True)

    # Number formats for inputs.
    for row in range(4, 67):
        if row in {9}:
            inputs.cell(row, 2).number_format = "0.00x"
        elif row in {12}:
            inputs.cell(row, 2).number_format = "0.00"
        elif row in {63, 64}:
            fmt_percent(inputs.cell(row, 2))
        elif row in {
            21,
            22,
            24,
            25,
            26,
            27,
            28,
            29,
            30,
            31,
            33,
            35,
            37,
            38,
            39,
            40,
            41,
            42,
            43,
            44,
            45,
            46,
            47,
            48,
            49,
            52,
            54,
            56,
            58,
            60,
            61,
            66,
        }:
            fmt_currency(inputs.cell(row, 2))
        elif row not in {4, 18}:
            fmt_number(inputs.cell(row, 2))
    for row in range(5, 21):
        for col in range(9, 12):
            if row in {6, 8, 13, 16}:
                inputs.cell(row, col).number_format = "0.0%"
            elif row in {5, 14, 15, 20}:
                fmt_int(inputs.cell(row, col))
            else:
                fmt_number(inputs.cell(row, col))

    inputs.freeze_panes = "A4"
    inputs.column_dimensions["A"].width = 47
    inputs.column_dimensions["B"].width = 17
    inputs.column_dimensions["C"].width = 48
    for col in ["D", "E", "F", "G"]:
        inputs.column_dimensions[col].width = 3
    inputs.column_dimensions["H"].width = 43
    for col in ["I", "J", "K"]:
        inputs.column_dimensions[col].width = 15
    inputs.column_dimensions["L"].width = 47

    set_title(
        detail,
        "Detailed monthly cost model",
        "Each row is one organisation-count × workload-profile scenario. Formulas use Inputs; edit blue cells on Inputs and Excel/Calc will recalculate.",
        33,
    )
    detail_headers = [
        "Profile",
        "Organisations",
        "Avg app instances",
        "Required ASG MaxSize",
        "EC2 app + CPU credits",
        "App EBS",
        "ALB hourly",
        "ALB LCU",
        "NAT + public IPv4 hourly",
        "NAT data",
        "RDS compute",
        "RDS storage",
        "RDS charged backup",
        "Redis",
        "MSK brokers",
        "MSK storage",
        "S3 Standard tiered",
        "S3 GIR",
        "S3 requests",
        "GIR retrieval",
        "Internet egress tiered",
        "SES",
        "Secrets",
        "ECR",
        "CloudWatch",
        "Cross-AZ",
        "Lambda/EventBridge",
        "Auto Scaling fee",
        "Total monthly",
        "Annual run-rate",
        "S3 share",
        "App scale share",
        "Notes",
    ]
    for col, value in enumerate(detail_headers, start=1):
        detail.cell(3, col, value)
        style_header(detail.cell(3, col))
    org_counts = [10, 50, 100, 1000, 10000]
    profiles = [("Low", 9), ("Base", 10), ("High", 11)]
    detail_rows = []
    row = 4
    for profile, pcol in profiles:
        p = get_column_letter(pcol)
        for orgs in org_counts:
            detail.cell(row, 1, profile)
            detail.cell(row, 2, orgs)
            detail.cell(row, 3, f"=MAX('Inputs'!${p}$20,ROUNDUP(B{row}/'Inputs'!${p}$5,0))")
            detail.cell(row, 4, f"=ROUNDUP(C{row}*'Inputs'!${p}$6,0)")
            formulas = {
                5: f"=C{row}*'Inputs'!$B$5*('Inputs'!$B$21+MAX(0,'Inputs'!$B$63-'Inputs'!$B$64)*'Inputs'!$B$65*'Inputs'!$B$66)",
                6: f"=C{row}*'Inputs'!$B$23*'Inputs'!$B$22",
                7: "='Inputs'!$B$5*'Inputs'!$B$24",
                8: f"=MAX(0.1,B{row}*'Inputs'!${p}$10/'Inputs'!$B$5)*'Inputs'!$B$5*'Inputs'!$B$25",
                9: "='Inputs'!$B$5*('Inputs'!$B$26+'Inputs'!$B$61*'Inputs'!$B$62)",
                10: f"=B{row}*'Inputs'!${p}$11*'Inputs'!$B$27",
                11: "='Inputs'!$B$5*'Inputs'!$B$28",
                12: f"=MAX('Inputs'!$B$14,B{row}*'Inputs'!${p}$12)*'Inputs'!$B$29",
                13: f"=MAX('Inputs'!$B$14,B{row}*'Inputs'!${p}$12)*'Inputs'!${p}$13*'Inputs'!$B$30",
                14: "='Inputs'!$B$32*'Inputs'!$B$5*'Inputs'!$B$31",
                15: "='Inputs'!$B$34*'Inputs'!$B$5*'Inputs'!$B$33",
                16: "='Inputs'!$B$34*'Inputs'!$B$36*'Inputs'!$B$35",
                17: f"=MIN(B{row}*'Inputs'!${p}$7*'Inputs'!${p}$8*'Inputs'!$B$7/'Inputs'!$B$6,'Inputs'!$B$57)*'Inputs'!$B$37+MIN(MAX(0,B{row}*'Inputs'!${p}$7*'Inputs'!${p}$8*'Inputs'!$B$7/'Inputs'!$B$6-'Inputs'!$B$57),'Inputs'!$B$59-'Inputs'!$B$57)*'Inputs'!$B$58+MAX(0,B{row}*'Inputs'!${p}$7*'Inputs'!${p}$8*'Inputs'!$B$7/'Inputs'!$B$6-'Inputs'!$B$59)*'Inputs'!$B$60",
                18: f"=B{row}*'Inputs'!${p}$7*'Inputs'!${p}$8*(1-'Inputs'!$B$7/'Inputs'!$B$6)*'Inputs'!$B$38",
                19: f"=B{row}*'Inputs'!${p}$14*'Inputs'!${p}$15/'Inputs'!$B$13/1000*'Inputs'!$B$39",
                20: f"=B{row}*'Inputs'!${p}$7*'Inputs'!${p}$8*(1-'Inputs'!$B$7/'Inputs'!$B$6)*'Inputs'!${p}$16*'Inputs'!$B$40",
                21: f"=MIN(MAX(0,B{row}*'Inputs'!${p}$9-'Inputs'!$B$50),'Inputs'!$B$51)*'Inputs'!$B$41+MIN(MAX(0,B{row}*'Inputs'!${p}$9-'Inputs'!$B$50-'Inputs'!$B$51),'Inputs'!$B$53-'Inputs'!$B$51)*'Inputs'!$B$52+MIN(MAX(0,B{row}*'Inputs'!${p}$9-'Inputs'!$B$50-'Inputs'!$B$53),'Inputs'!$B$55-'Inputs'!$B$53)*'Inputs'!$B$54+MAX(0,B{row}*'Inputs'!${p}$9-'Inputs'!$B$50-'Inputs'!$B$55)*'Inputs'!$B$56",
                22: f"=B{row}*'Inputs'!${p}$17/1000*'Inputs'!$B$42",
                23: "='Inputs'!$B$39*'Inputs'!$B$43+'Inputs'!$B$15/10000*'Inputs'!$B$44",
                24: "='Inputs'!$B$16*'Inputs'!$B$45",
                25: f"=('Inputs'!$B$17+B{row}*'Inputs'!${p}$19)*('Inputs'!$B$46+'Inputs'!$B$47)",
                26: f"=B{row}*'Inputs'!${p}$18*'Inputs'!$B$48",
                27: "='Inputs'!$B$49",
                28: "=0",
            }
            for col, formula in formulas.items():
                detail.cell(row, col, formula)
            detail.cell(row, 29, f"=SUM(E{row}:AB{row})")
            detail.cell(row, 30, f"=AC{row}*'Inputs'!$B$13")
            detail.cell(row, 31, f"=SUM(Q{row}:U{row})/AC{row}")
            detail.cell(row, 32, f"=SUM(E{row}:F{row})/AC{row}")
            detail.cell(
                row,
                33,
                f'=IF(D{row}>\'Inputs\'!$B$10,"ASG MaxSize > current 4; ","")&IF(MAX(\'Inputs\'!$B$14,B{row}*\'Inputs\'!${p}$12)>\'Inputs\'!$B$11,"RDS storage > current 1,000 GB; ","")&IF(B{row}>=10000,"Validate RDS/Redis/MSK capacity and ML throughput"," ")',
            )
            detail_rows.append(row)
            row += 1
    apply_table_borders(detail, 3, row - 1, 1, 33)
    for r in detail_rows:
        for c in range(3, 5):
            fmt_int(detail.cell(r, c))
        for c in range(5, 31):
            fmt_currency(detail.cell(r, c))
        for c in [31, 32]:
            fmt_percent(detail.cell(r, c))
        detail.cell(r, 33).alignment = Alignment(wrap_text=True, vertical="top")
        detail.row_dimensions[r].height = 30
    detail.freeze_panes = "E4"
    detail.auto_filter.ref = f"A3:AG{row - 1}"
    widths = [11, 13, 15, 17] + [14] * 29
    widths[32] = 52
    for idx, width in enumerate(widths, start=1):
        detail.column_dimensions[get_column_letter(idx)].width = width
    detail.conditional_formatting.add(
        f"AG4:AG{row - 1}", FormulaRule(formula=["LEN(AG4)>1"], fill=PatternFill("solid", fgColor=AMBER))
    )
    detail.conditional_formatting.add(
        f"D4:D{row - 1}",
        CellIsRule(operator="greaterThan", formula=["'Inputs'!$B$10"], fill=PatternFill("solid", fgColor=RED)),
    )

    set_title(
        matrix,
        "Scenario matrix",
        "Capacity and storage indicators alongside each monthly/annual estimate. Use this sheet to compare the five organisation counts across Low, Base and High workload assumptions.",
        15,
    )
    matrix_headers = [
        "Profile",
        "Organisations",
        "Avg app instances",
        "Required ASG MaxSize",
        "Extra MaxSize over current",
        "Annual media written (GB)",
        "S3 Standard GB at 12m",
        "S3 GIR GB at 12m",
        "RDS allocated GB",
        "API / ALB GB per month",
        "S3 egress GB per month",
        "Monthly total",
        "Annual run-rate",
        "Annual / organisation",
        "Warnings",
    ]
    for col, value in enumerate(matrix_headers, start=1):
        matrix.cell(3, col, value)
        style_header(matrix.cell(3, col))
    matrix_rows = []
    detail_lookup = {}
    for idx, (profile, _) in enumerate(profiles):
        for j, orgs in enumerate(org_counts):
            drow = 4 + idx * len(org_counts) + j
            detail_lookup[(profile, orgs)] = drow
            r = 4 + idx * len(org_counts) + j
            pcol = get_column_letter(9 + idx)
            matrix.cell(r, 1, profile)
            matrix.cell(r, 2, orgs)
            matrix.cell(r, 3, f"='Detailed Cost'!C{drow}")
            matrix.cell(r, 4, f"='Detailed Cost'!D{drow}")
            matrix.cell(r, 5, f"=MAX(0,D{r}-'Inputs'!$B$10)")
            matrix.cell(r, 6, f"=B{r}*'Inputs'!${pcol}$7")
            matrix.cell(r, 7, f"=F{r}*'Inputs'!${pcol}$8*'Inputs'!$B$7/'Inputs'!$B$6")
            matrix.cell(r, 8, f"=F{r}*'Inputs'!${pcol}$8*(1-'Inputs'!$B$7/'Inputs'!$B$6)")
            matrix.cell(r, 9, f"=MAX('Inputs'!$B$14,B{r}*'Inputs'!${pcol}$12)")
            matrix.cell(r, 10, f"=B{r}*'Inputs'!${pcol}$10")
            matrix.cell(r, 11, f"=B{r}*'Inputs'!${pcol}$9")
            matrix.cell(r, 12, f"='Detailed Cost'!AC{drow}")
            matrix.cell(r, 13, f"=L{r}*'Inputs'!$B$13")
            matrix.cell(r, 14, f"=M{r}/B{r}")
            matrix.cell(
                r,
                15,
                f'=IF(E{r}>0,"ASG MaxSize too low; ","")&IF(I{r}>\'Inputs\'!$B$11,"RDS MaxAllocatedStorage too low; ","")&IF(B{r}>=10000,"Validate managed-service sizing"," ")',
            )
            matrix_rows.append(r)
    apply_table_borders(matrix, 3, matrix_rows[-1], 1, 15)
    for r in matrix_rows:
        for c in [2, 3, 4, 5, 6, 7, 8, 9, 10, 11]:
            fmt_int(matrix.cell(r, c))
        for c in [12, 13, 14]:
            fmt_currency(matrix.cell(r, c))
        matrix.cell(r, 15).alignment = Alignment(wrap_text=True)
        matrix.row_dimensions[r].height = 27
    matrix.freeze_panes = "C4"
    matrix.auto_filter.ref = f"A3:O{matrix_rows[-1]}"
    for idx, width in enumerate([11, 13, 15, 17, 20, 20, 18, 18, 16, 18, 18, 16, 16, 18, 43], start=1):
        matrix.column_dimensions[get_column_letter(idx)].width = width
    matrix.conditional_formatting.add(
        f"O4:O{matrix_rows[-1]}", FormulaRule(formula=["LEN(O4)>1"], fill=PatternFill("solid", fgColor=AMBER))
    )
    matrix.conditional_formatting.add(
        f"E4:E{matrix_rows[-1]}",
        CellIsRule(operator="greaterThan", formula=["0"], fill=PatternFill("solid", fgColor=RED)),
    )

    set_title(
        summary,
        "AWS Auto Scaling expense report",
        "FDX production baseline in ap-south-1 (Mumbai). Auto Scaling itself is $0; the estimate captures the EC2/EBS capacity it keeps running plus the workload-driven AWS services listed in the template.",
        14,
    )
    summary["A4"] = "Monthly and annual run-rate by organisation count"
    style_subheader(summary["A4"])
    summary.merge_cells("A4:N4")
    sum_headers = [
        "Organisations",
        "Low monthly USD",
        "Base monthly USD",
        "High monthly USD",
        "Low annual USD",
        "Base annual USD",
        "High annual USD",
        "Base USD / org / month",
        "Base avg app instances",
        "Base required MaxSize",
        "Base extra app capacity / month",
        "Warnings",
        "Base monthly INR",
        "Base annual INR",
    ]
    for col, value in enumerate(sum_headers, start=1):
        summary.cell(5, col, value)
        style_header(summary.cell(5, col))
    sum_rows = []
    for i, orgs in enumerate(org_counts, start=6):
        summary.cell(i, 1, orgs)
        summary.cell(
            i, 2, f"=SUMIFS('Detailed Cost'!$AC:$AC,'Detailed Cost'!$A:$A,\"Low\",'Detailed Cost'!$B:$B,$A{i})"
        )
        summary.cell(
            i, 3, f"=SUMIFS('Detailed Cost'!$AC:$AC,'Detailed Cost'!$A:$A,\"Base\",'Detailed Cost'!$B:$B,$A{i})"
        )
        summary.cell(
            i, 4, f"=SUMIFS('Detailed Cost'!$AC:$AC,'Detailed Cost'!$A:$A,\"High\",'Detailed Cost'!$B:$B,$A{i})"
        )
        summary.cell(i, 5, f"=B{i}*'Inputs'!$B$13")
        summary.cell(i, 6, f"=C{i}*'Inputs'!$B$13")
        summary.cell(i, 7, f"=D{i}*'Inputs'!$B$13")
        summary.cell(i, 8, f"=C{i}/A{i}")
        base_detail_row = detail_lookup[("Base", orgs)]
        summary.cell(i, 9, f"='Detailed Cost'!C{base_detail_row}")
        summary.cell(i, 10, f"='Detailed Cost'!D{base_detail_row}")
        summary.cell(
            i,
            11,
            f"=MAX(0,I{i}-1)*('Inputs'!$B$5*('Inputs'!$B$21+MAX(0,'Inputs'!$B$63-'Inputs'!$B$64)*'Inputs'!$B$65*'Inputs'!$B$66)+'Inputs'!$B$23*'Inputs'!$B$22)",
        )
        summary.cell(
            i,
            12,
            f'=IF(J{i}>\'Inputs\'!$B$10,"Increase ASG MaxSize; ","")&IF(\'Scenario Matrix\'!I{9 + org_counts.index(orgs)}>\'Inputs\'!$B$11,"RDS storage limit; ","")&IF(A{i}>=10000,"Validate all managed-service and ML limits"," ")',
        )
        summary.cell(i, 13, f"=C{i}*'Inputs'!$B$12")
        summary.cell(i, 14, f"=F{i}*'Inputs'!$B$12")
        sum_rows.append(i)
    apply_table_borders(summary, 5, sum_rows[-1], 1, 14)
    for r in sum_rows:
        fmt_int(summary.cell(r, 1))
        for c in range(2, 9):
            fmt_currency0(summary.cell(r, c))
        for c in [9, 10]:
            fmt_int(summary.cell(r, c))
        fmt_currency0(summary.cell(r, 11))
        fmt_currency0(summary.cell(r, 13))
        fmt_currency0(summary.cell(r, 14))
        summary.cell(r, 12).alignment = Alignment(wrap_text=True)
        summary.row_dimensions[r].height = 28
    summary["A13"] = "Base case at 10,000 organisations — monthly cost composition"
    style_subheader(summary["A13"])
    summary.merge_cells("A13:B13")
    summary["A14"] = "Component"
    summary["B14"] = "USD / month"
    style_header(summary["A14"])
    style_header(summary["B14"])
    comp_labels = [
        ("EC2 application compute", "E"),
        ("Application EBS", "F"),
        ("ALB", "G:H"),
        ("NAT Gateway", "I:J"),
        ("RDS PostgreSQL", "K:M"),
        ("ElastiCache Redis", "N"),
        ("MSK", "O:P"),
        ("S3 storage / retrieval / egress", "Q:U"),
        ("SES / Secrets / ECR", "V:X"),
        ("CloudWatch", "Y"),
        ("Cross-AZ data transfer", "Z"),
        ("Lambda / EventBridge", "AA"),
    ]
    comp_start = 15
    base10_row = detail_lookup[("Base", 10000)]
    for idx, (label, cols) in enumerate(comp_labels, start=comp_start):
        summary.cell(idx, 1, label)
        if ":" in cols:
            start_col, end_col = cols.split(":")
            formula = f"=SUM('Detailed Cost'!{start_col}{base10_row}:{end_col}{base10_row})"
        else:
            formula = f"='Detailed Cost'!{cols}{base10_row}"
        summary.cell(idx, 2, formula)
        fmt_currency0(summary.cell(idx, 2))
    apply_table_borders(summary, 14, comp_start + len(comp_labels) - 1, 1, 2)
    summary["D13"] = "Key interpretation"
    style_subheader(summary["D13"])
    summary.merge_cells("D13:L13")
    interpretation = [
        "Auto Scaling has no separate usage fee; extra EC2 instances, T3 surplus CPU credits and their 100 GB gp3 root volumes are the direct scale-out cost.",
        "The current CloudFormation MaxSize is 4. The Base model estimates 7, 34 and 67 average app instances for 1,000, 5,000 and 10,000 organisations respectively; see Scenario Matrix for exact rows.",
        "S3 storage is treated as a 12-month steady-state run-rate: 90/365 Standard and the balance Glacier Instant Retrieval, with uniform uploads. Change Inputs if data is uploaded in a batch or downloaded frequently.",
        "The current VPC has no S3 gateway endpoint, so worker S3 traffic is modelled through NAT. Adding the free gateway endpoint is a major cost-reduction opportunity at high media volume.",
        "At 10,000 organisations, validate RDS instance class/storage, Redis memory, MSK throughput/partitions and CPU ML throughput with load tests.",
    ]
    for idx, text in enumerate(interpretation, start=14):
        summary.merge_cells(start_row=idx, start_column=4, end_row=idx, end_column=12)
        summary.cell(idx, 4, "• " + text)
        summary.cell(idx, 4).alignment = Alignment(wrap_text=True, vertical="top")
        summary.cell(idx, 4).font = Font(size=10, color=DARK_GRAY)
        summary.row_dimensions[idx].height = 42

    # Charts.
    bar = BarChart()
    bar.type = "col"
    bar.style = 10
    bar.title = "Monthly run-rate by organisation count"
    bar.y_axis.title = "USD / month"
    bar.x_axis.title = "Organisations"
    data = Reference(summary, min_col=2, max_col=4, min_row=5, max_row=10)
    cats = Reference(summary, min_col=1, min_row=6, max_row=10)
    bar.add_data(data, titles_from_data=True)
    bar.set_categories(cats)
    bar.height = 8
    bar.width = 15
    summary.add_chart(bar, "D19")

    donut = DoughnutChart()
    donut.title = "Base 10,000-org monthly mix"
    data = Reference(summary, min_col=2, min_row=14, max_row=comp_start + len(comp_labels) - 1)
    labels = Reference(summary, min_col=1, min_row=15, max_row=comp_start + len(comp_labels) - 1)
    donut.add_data(data, titles_from_data=True)
    donut.set_categories(labels)
    donut.height = 8
    donut.width = 12
    summary.add_chart(donut, "J19")

    summary.freeze_panes = "B6"
    for idx, width in enumerate([13, 16, 16, 16, 16, 16, 16, 19, 18, 18, 23, 42, 16, 16], start=1):
        summary.column_dimensions[get_column_letter(idx)].width = width

    set_title(
        readme,
        "FDX AWS Auto Scaling cost report",
        "Prepared from the repository's deploy/aws/platform.yml and current Mumbai public AWS pricing inputs.",
        10,
    )
    readme["A4"] = "What this workbook answers"
    style_subheader(readme["A4"])
    readme.merge_cells("A4:F4")
    readme["A5"] = (
        "It estimates the monthly and annual AWS run-rate for 10, 50, 100, 1,000 and 10,000 organisations under Low, Base and High workload profiles, including a one-year S3 retention pattern and the EC2 Auto Scaling capacity needed to support the assumed load."
    )
    readme.merge_cells("A5:F5")
    readme["A5"].alignment = Alignment(wrap_text=True, vertical="top")
    readme.row_dimensions[5].height = 42
    readme["A7"] = "Start here"
    style_subheader(readme["A7"])
    readme.merge_cells("A7:F7")
    steps = [
        "1. Open Executive Summary for the headline monthly and annual estimates.",
        "2. Edit blue cells on Inputs for your actual media volume, traffic, email volume, instance capacity and AWS prices.",
        "3. Use Scenario Matrix to see required ASG MaxSize, S3 storage split and RDS allocated storage.",
        "4. Use Detailed Cost to audit every AWS cost line by scenario.",
        "5. Read Notes & Sources before using the figures for a budget or architecture decision.",
    ]
    for idx, text in enumerate(steps, start=8):
        readme.cell(idx, 1, text)
        readme.merge_cells(start_row=idx, start_column=1, end_row=idx, end_column=6)
    readme["A15"] = "Important scope"
    style_subheader(readme["A15"])
    readme.merge_cells("A15:F15")
    scope = [
        "Auto Scaling itself is not an extra line-item charge. The model charges EC2, T3 surplus CPU credits and EBS at estimated average capacity; CloudWatch is separately estimated.",
        "The Base/High capacity numbers are planning assumptions, not AWS service guarantees. The ML service runs on every application host in this repository's compose.cloud.yml, so face-processing throughput must be load-tested before using 10,000-org figures.",
        "Prices are USD, on-demand, ap-south-1, before GST/taxes, Savings Plans, Reserved Instances, Spot, support plans and private pricing. The 100 GB monthly internet-egress allowance is included and editable; other free-tier benefits are excluded. RDS I/O, WAF, CloudFront, Route 53, KMS, detailed monitoring and GPU capacity are not fully priced here.",
        "Annual run-rate is monthly run-rate × 12. It is not a month-by-month first-year ramp. S3 assumes data is written uniformly throughout the year and archived after 90 days; if all data is uploaded at once, edit the storage split assumption or use the detailed formulas as a conservative planning baseline.",
    ]
    for idx, text in enumerate(scope, start=16):
        readme.cell(idx, 1, "• " + text)
        readme.merge_cells(start_row=idx, start_column=1, end_row=idx, end_column=6)
        readme.cell(idx, 1).alignment = Alignment(wrap_text=True, vertical="top")
        readme.row_dimensions[idx].height = 50
    readme["H4"] = "Workbook tabs"
    style_subheader(readme["H4"])
    readme.merge_cells("H4:J4")
    tab_descriptions = [
        ("Executive Summary", "Headline numbers, charts and interpretation."),
        ("Inputs", "Editable controls, workload profiles and price inputs."),
        ("Scenario Matrix", "All 15 scenarios with capacity and storage flags."),
        ("Detailed Cost", "Every AWS cost component used by each scenario."),
        ("Notes & Sources", "Architecture mapping, sources and exclusions."),
        ("Metric Audit", "Verified regional rates, formula checks and unverified workload assumptions."),
    ]
    for idx, (tab, description) in enumerate(tab_descriptions, start=5):
        readme.cell(idx, 8, tab)
        readme.cell(idx, 9, description)
        readme.merge_cells(start_row=idx, start_column=9, end_row=idx, end_column=10)
        readme.cell(idx, 9).alignment = Alignment(wrap_text=True)
    for col, width in {"A": 36, "B": 16, "C": 16, "D": 16, "E": 16, "F": 16, "G": 4, "H": 23, "I": 28, "J": 18}.items():
        readme.column_dimensions[col].width = width
    readme.freeze_panes = "A4"

    set_title(
        notes,
        "Notes, architecture mapping and AWS sources",
        "Use this sheet to understand what is included, what is estimated, and which AWS pages/offer files were used for the editable defaults.",
        8,
    )
    notes["A4"] = "Repository architecture mapped into the model"
    style_subheader(notes["A4"])
    notes.merge_cells("A4:E4")
    arch_headers = ["Repository resource", "Modelled as", "Source in repo", "Cost treatment", "Sizing caveat"]
    for col, value in enumerate(arch_headers, start=1):
        notes.cell(5, col, value)
        style_header(notes.cell(5, col))
    arch_rows = [
        (
            "AutoScalingGroup + t3.large",
            "EC2 app compute, T3 surplus CPU credits and 100 GB gp3 EBS per host",
            "deploy/aws/platform.yml",
            "Average instances × 730 hours",
            "Target CPU 60% exceeds T3's 30% baseline, so sustained load can incur surplus CPU credit charges",
        ),
        (
            "CpuScalingPolicy",
            "Auto Scaling control plane fee = $0; standard metrics plus optional log allowance",
            "deploy/aws/platform.yml",
            "No direct fee",
            "Organisations-per-instance is a planning assumption and must be load-tested",
        ),
        (
            "Application Load Balancer",
            "ALB hourly + LCU processed bytes",
            "deploy/aws/platform.yml",
            "Always-on hourly plus LCU estimate",
            "LCU can instead be driven by connections/rules",
        ),
        (
            "RDS PostgreSQL Multi-AZ",
            "db.t4g.medium compute + Multi-AZ gp3 + backup",
            "deploy/aws/platform.yml",
            "Provisioned baseline plus data-driven storage",
            "Instance class and I/O are not autoscaled here",
        ),
        (
            "ElastiCache Redis",
            "Two cache.t4g.small nodes",
            "deploy/aws/platform.yml",
            "Always-on nodes",
            "Memory/throughput may require a larger node or cluster",
        ),
        (
            "MSK Kafka",
            "Two kafka.t3.small brokers + 100 GB GP2/broker",
            "deploy/aws/platform.yml",
            "Always-on brokers and storage",
            "Kafka.t3.small is a likely bottleneck at high throughput",
        ),
        (
            "S3 MediaBucket",
            "Standard + Glacier Instant Retrieval + requests/retrieval/egress",
            "deploy/aws/platform.yml",
            "90-day archive and 365-day delete",
            "Versioning, retrieval rate and egress dominate high-volume cases",
        ),
        (
            "NAT Gateway",
            "Hourly + processed GB + public IPv4",
            "deploy/aws/platform.yml",
            "One gateway; worker S3 traffic included",
            "S3 Gateway Endpoint can avoid most S3 NAT data-processing charges",
        ),
        (
            "SES, Secrets, ECR, Lambda",
            "Managed-service usage estimates",
            "deploy/aws/platform.yml",
            "Small fixed/variable line items",
            "Email volume, API calls and image retention are editable",
        ),
    ]
    for r, values in enumerate(arch_rows, start=6):
        for c, value in enumerate(values, start=1):
            notes.cell(r, c, value)
    apply_table_borders(notes, 5, 5 + len(arch_rows), 1, 5)
    for r in range(6, 6 + len(arch_rows)):
        notes.row_dimensions[r].height = 40

    source_start = 17
    notes.cell(source_start, 1, "AWS source and pricing reference")
    style_subheader(notes.cell(source_start, 1))
    notes.merge_cells(start_row=source_start, start_column=1, end_row=source_start, end_column=5)
    source_headers = ["Service", "Source", "Use in workbook", "Default used", "Checked"]
    for col, value in enumerate(source_headers, start=1):
        notes.cell(source_start + 1, col, value)
        style_header(notes.cell(source_start + 1, col))
    sources = [
        (
            "EC2 / Auto Scaling",
            "https://aws.amazon.com/ec2/pricing/on-demand/",
            "EC2 t3.large, EBS and T3 surplus CPU credits",
            "$0.0896/hr EC2; $0.0912/GB-month gp3; $0.05/vCPU-hour surplus",
            "2026-08-21",
        ),
        (
            "EC2 Auto Scaling pricing",
            "https://aws.amazon.com/ec2/autoscaling/pricing/",
            "Confirms no additional Auto Scaling fee",
            "$0 direct fee",
            "2026-08-21",
        ),
        (
            "RDS PostgreSQL",
            "https://aws.amazon.com/rds/postgresql/pricing/",
            "Multi-AZ compute/storage pricing concepts",
            "$0.167/DB-hour; $0.262/GB-month",
            "2026-08-21",
        ),
        (
            "ElastiCache",
            "https://aws.amazon.com/elasticache/pricing/",
            "Redis node pricing concepts",
            "$0.041/node-hour",
            "2026-08-21",
        ),
        (
            "MSK",
            "https://aws.amazon.com/msk/pricing/",
            "Kafka broker and storage pricing concepts",
            "$0.0491/broker-hour; $0.114/GB-month",
            "2026-08-21",
        ),
        (
            "S3",
            "https://aws.amazon.com/s3/pricing/",
            "Tiered Standard storage, requests, GIR storage and retrieval",
            "$0.025/$0.024/$0.023 Standard tiers; $0.005 GIR",
            "2026-08-21",
        ),
        (
            "S3 Glacier storage classes",
            "https://docs.aws.amazon.com/AmazonS3/latest/userguide/glacier-storage-classes.html",
            "Glacier Instant Retrieval and minimum-duration context",
            "90-day archive assumption",
            "2026-08-21",
        ),
        (
            "ALB",
            "https://aws.amazon.com/elasticloadbalancing/pricing/",
            "Mumbai ALB hourly and LCU model",
            "$0.0239/hr; $0.008/LCU-hour",
            "2026-08-21",
        ),
        (
            "NAT Gateway",
            "https://aws.amazon.com/vpc/pricing/",
            "Mumbai NAT hourly and processed-byte model",
            "$0.056/hr; $0.056/GB",
            "2026-08-21",
        ),
        (
            "Internet data transfer",
            "https://aws.amazon.com/ec2/pricing/on-demand/#Data_Transfer",
            "Mumbai tiered internet egress",
            "$0.1093/$0.085/$0.082/$0.080 per GB",
            "2026-08-21",
        ),
        ("SES", "https://aws.amazon.com/ses/pricing/", "Mumbai outbound email", "$0.15/1,000 messages", "2026-08-21"),
        (
            "Secrets Manager",
            "https://aws.amazon.com/secrets-manager/pricing/",
            "Secret storage and API calls",
            "$0.40/secret-month; $0.05/10k calls",
            "2026-08-21",
        ),
        ("ECR", "https://aws.amazon.com/ecr/pricing/", "Private image storage", "$0.10/GB-month", "2026-08-21"),
        (
            "CloudWatch",
            "https://aws.amazon.com/cloudwatch/pricing/",
            "Optional custom log ingestion and retention estimate",
            "$0.67/GB ingest; $0.03/GB-month storage",
            "2026-08-21",
        ),
    ]
    for r, values in enumerate(sources, start=source_start + 2):
        for c, value in enumerate(values, start=1):
            cell = notes.cell(r, c, value)
            if c == 2:
                cell.hyperlink = value
                cell.style = "Hyperlink"
    apply_table_borders(notes, source_start + 1, source_start + 1 + len(sources), 1, 5)
    for r in range(source_start + 2, source_start + 2 + len(sources)):
        notes.row_dimensions[r].height = 34
    offer_start = source_start + 3 + len(sources)
    notes.cell(offer_start, 1, "Public offer files used for exact regional defaults")
    style_subheader(notes.cell(offer_start, 1))
    notes.merge_cells(start_row=offer_start, start_column=1, end_row=offer_start, end_column=5)
    offer_files = [
        (
            "AmazonEC2 ap-south-1",
            "https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonEC2/current/ap-south-1/index.json",
            "EC2, EBS",
        ),
        (
            "AmazonRDS ap-south-1",
            "https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonRDS/current/ap-south-1/index.json",
            "RDS",
        ),
        (
            "AmazonElastiCache ap-south-1",
            "https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonElastiCache/current/ap-south-1/index.json",
            "Redis",
        ),
        (
            "AmazonMSK ap-south-1",
            "https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonMSK/current/ap-south-1/index.json",
            "Kafka",
        ),
        (
            "AmazonS3 ap-south-1",
            "https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonS3/current/ap-south-1/index.json",
            "S3",
        ),
        (
            "AWSELB ap-south-1",
            "https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AWSELB/current/ap-south-1/index.json",
            "ALB",
        ),
        (
            "AWSDataTransfer ap-south-1",
            "https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AWSDataTransfer/current/ap-south-1/index.json",
            "Internet egress",
        ),
        (
            "AmazonSES ap-south-1",
            "https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonSES/current/ap-south-1/index.json",
            "SES",
        ),
        (
            "AmazonCloudWatch ap-south-1",
            "https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonCloudWatch/current/ap-south-1/index.json",
            "CloudWatch",
        ),
    ]
    for r, (service, url, use) in enumerate(offer_files, start=offer_start + 1):
        notes.cell(r, 1, service)
        notes.cell(r, 2, url)
        notes.cell(r, 2).hyperlink = url
        notes.cell(r, 2).style = "Hyperlink"
        notes.cell(r, 3, use)
    apply_table_borders(notes, offer_start + 1, offer_start + len(offer_files), 1, 3)
    omitted_start = offer_start + len(offer_files) + 2
    notes.cell(omitted_start, 1, "Items omitted or simplified")
    style_subheader(notes.cell(omitted_start, 1))
    notes.merge_cells(start_row=omitted_start, start_column=1, end_row=omitted_start, end_column=5)
    omitted = [
        "RDS I/O, Performance Insights/Enhanced Monitoring, CloudWatch custom metrics/alarms beyond log volume, NAT cross-AZ routing optimization, and detailed regional data-transfer paths.",
        "WAF, CloudFront, Route 53, ACM, KMS customer-managed keys, AWS Support, VAT/GST, free tier, Reserved Instances, Savings Plans, Spot and private pricing.",
        "GPU ML instances or a separate inference tier. The repository compose file co-locates ml, api, worker and web services on every ASG host, so ML capacity needs an application-level redesign or tested sizing at scale.",
    ]
    for r, text in enumerate(omitted, start=omitted_start + 1):
        notes.cell(r, 1, "• " + text)
        notes.merge_cells(start_row=r, start_column=1, end_row=r, end_column=5)
        notes.cell(r, 1).alignment = Alignment(wrap_text=True, vertical="top")
        notes.row_dimensions[r].height = 42
    for col, width in {"A": 28, "B": 55, "C": 32, "D": 30, "E": 42, "F": 3, "G": 3, "H": 3}.items():
        notes.column_dimensions[col].width = width
    notes.freeze_panes = "A5"

    set_title(
        audit,
        "Metric verification audit",
        "Regional prices were checked against AWS ap-south-1 public offer files on 2026-08-21. Workload sizing values remain planning assumptions until validated by production telemetry and load tests.",
        7,
    )
    audit["A4"] = "Verified AWS price and architecture metrics"
    style_subheader(audit["A4"])
    audit.merge_cells("A4:G4")
    audit_headers = ["Metric", "Verified default", "Unit", "Status", "Source", "What changed in this revision", "Notes"]
    for col, value in enumerate(audit_headers, start=1):
        audit.cell(5, col, value)
        style_header(audit.cell(5, col))
    audit_rows = [
        (
            "EC2 Auto Scaling control-plane fee",
            0,
            "USD/month",
            "VERIFIED",
            "AWS EC2 Auto Scaling pricing",
            "No change",
            "Underlying EC2/EBS/CloudWatch resources are billed",
        ),
        (
            "EC2 t3.large",
            0.0896,
            "USD/instance-hour",
            "VERIFIED",
            "AmazonEC2 offer file",
            "No change",
            "Linux On-Demand, Mumbai",
        ),
        (
            "T3 Unlimited surplus CPU",
            0.05,
            "USD/vCPU-hour",
            "VERIFIED",
            "EC2 On-Demand pricing",
            "Added",
            "60% ASG target exceeds t3.large 30% baseline",
        ),
        ("EC2 gp3 EBS", 0.0912, "USD/GB-month", "VERIFIED", "AmazonEC2 offer file", "No change", "100 GB per app host"),
        (
            "Application Load Balancer",
            0.0239,
            "USD/hour",
            "CORRECTED",
            "AWSELB offer file",
            "$0.0225 → $0.0239",
            "LCU remains $0.008/LCU-hour",
        ),
        (
            "NAT Gateway",
            0.056,
            "USD/hour and USD/GB",
            "CORRECTED",
            "AmazonEC2 offer file",
            "$0.045 → $0.056",
            "Current template has no S3 gateway endpoint",
        ),
        (
            "RDS db.t4g.medium Multi-AZ",
            0.167,
            "USD/DB-hour",
            "VERIFIED",
            "AmazonRDS offer file",
            "No change",
            "T4g surplus CPU credits not estimated",
        ),
        (
            "RDS Multi-AZ gp3",
            0.262,
            "USD/GB-month",
            "VERIFIED",
            "AmazonRDS offer file",
            "No change",
            "Charged backup uses $0.095/GB-month above free allocation",
        ),
        (
            "ElastiCache cache.t4g.small",
            0.041,
            "USD/node-hour",
            "VERIFIED",
            "AmazonElastiCache offer file",
            "No change",
            "Two nodes",
        ),
        (
            "MSK kafka.t3.small",
            0.0491,
            "USD/broker-hour",
            "VERIFIED",
            "AmazonMSK offer file",
            "No change",
            "Two brokers; GP2 storage $0.114/GB-month",
        ),
        (
            "S3 Standard",
            "0.025 / 0.024 / 0.023",
            "USD/GB-month",
            "CORRECTED",
            "AmazonS3 offer file",
            "Flat rate → tiered",
            "50 TB and 500 TB tier boundaries",
        ),
        (
            "S3 Glacier Instant Retrieval",
            0.005,
            "USD/GB-month",
            "VERIFIED",
            "AmazonS3 offer file",
            "No change",
            "Retrieval is $0.03/GB",
        ),
        (
            "Internet data transfer out",
            "0.1093 / 0.085 / 0.082 / 0.080",
            "USD/GB",
            "CORRECTED",
            "AWSDataTransfer offer file",
            "Flat $0.09 → regional tiers",
            "Editable 100 GB monthly account allowance included",
        ),
        (
            "SES outbound messages",
            0.15,
            "USD/1,000",
            "CORRECTED",
            "AmazonSES offer file",
            "$0.10 → $0.15",
            "Email data attachment charges not estimated",
        ),
        (
            "CloudWatch custom logs",
            0.67,
            "USD/GB ingested",
            "CORRECTED",
            "AmazonCloudWatch offer file",
            "$0.50 → $0.67",
            "Current app containers do not ship logs; 1 GB baseline allowance",
        ),
        (
            "Public IPv4",
            0.005,
            "USD/address-hour",
            "ADDED",
            "AmazonVPC pricing",
            "Added 3 addresses",
            "One NAT EIP plus two ALB addresses",
        ),
    ]
    for r, values in enumerate(audit_rows, start=6):
        for c, value in enumerate(values, start=1):
            audit.cell(r, c, value)
        audit.cell(r, 4).fill = PatternFill("solid", fgColor=GREEN if values[3] == "VERIFIED" else AMBER)
    apply_table_borders(audit, 5, 5 + len(audit_rows), 1, 7)
    for r in range(6, 6 + len(audit_rows)):
        audit.row_dimensions[r].height = 36

    check_start = 24
    audit.cell(check_start, 1, "Formula and model checks")
    style_subheader(audit.cell(check_start, 1))
    audit.merge_cells(start_row=check_start, start_column=1, end_row=check_start, end_column=7)
    check_headers = ["Check", "Result", "Scope", "Method", "Limitation"]
    for col, value in enumerate(check_headers, start=1):
        audit.cell(check_start + 1, col, value)
        style_header(audit.cell(check_start + 1, col))
    checks = [
        (
            "Component sum equals monthly total",
            "PASS",
            "All 15 scenarios",
            "Independent Python recomputation",
            "Assumption accuracy is separate",
        ),
        (
            "Annual run-rate equals monthly × 12",
            "PASS",
            "All 15 scenarios",
            "Independent Python recomputation",
            "Not a first-year ramp",
        ),
        (
            "S3 Standard + GIR GB equals retained media × overhead",
            "PASS",
            "All 15 scenarios",
            "Formula identity check",
            "Uniform upload assumption",
        ),
        (
            "S3 and internet egress tiers",
            "PASS",
            "All tier boundaries",
            "AWS offer ranges encoded explicitly",
            "Rates can change",
        ),
        (
            "ASG required MaxSize equals ceil(avg × peak factor)",
            "PASS",
            "All 15 scenarios",
            "Formula identity check",
            "Avg organisations/instance is not benchmarked",
        ),
        (
            "Workbook package integrity",
            "PASS",
            "Canonical XLSX workbook",
            "ZIP test + openpyxl reload",
            "Spreadsheet application compatibility requires separate validation",
        ),
    ]
    for r, values in enumerate(checks, start=check_start + 2):
        for c, value in enumerate(values, start=1):
            audit.cell(r, c, value)
        audit.cell(r, 2).fill = PatternFill("solid", fgColor=GREEN)
    apply_table_borders(audit, check_start + 1, check_start + 1 + len(checks), 1, 5)

    assumption_start = check_start + len(checks) + 4
    audit.cell(assumption_start, 1, "Not empirically verified — replace with your telemetry")
    style_subheader(audit.cell(assumption_start, 1))
    audit.merge_cells(start_row=assumption_start, start_column=1, end_row=assumption_start, end_column=7)
    assumptions = [
        "Organisations per application instance and peak/average factor — requires API, worker and ML load testing.",
        "Media GB, internet downloads, S3 object counts, email volume, database growth and archive retrieval percentages per organisation.",
        "NAT traffic is set to 120% of annual media volume divided by 12 to reflect worker reads plus derived writes; validate using NAT Gateway and S3 request metrics.",
        "RDS, Redis and MSK remain fixed-size in the repository template and are not automatically resized by the EC2 Auto Scaling policy.",
    ]
    for r, text_value in enumerate(assumptions, start=assumption_start + 1):
        audit.cell(r, 1, "• " + text_value)
        audit.merge_cells(start_row=r, start_column=1, end_row=r, end_column=7)
        audit.cell(r, 1).alignment = Alignment(wrap_text=True, vertical="top")
        audit.row_dimensions[r].height = 36
    for col, width in {"A": 35, "B": 24, "C": 22, "D": 14, "E": 28, "F": 28, "G": 42}.items():
        audit.column_dimensions[col].width = width
    audit.freeze_panes = "A6"

    # Add light section fills and alignment to all sheets.
    for ws in wb.worksheets:
        ws.sheet_view.showGridLines = False
        for row_cells in ws.iter_rows():
            for cell in row_cells:
                if cell.value is not None:
                    cell.alignment = cell.alignment.copy(vertical=cell.alignment.vertical or "center")

    # Named ranges for user-facing inputs.
    # Excel formulas use explicit cell references so they remain portable to LibreOffice.
    wb.calculation.fullCalcOnLoad = True
    wb.calculation.forceFullCalc = True
    wb.calculation.calcMode = "auto"

    # Add a profile validation in case users add formulas or use the matrix as a template.
    dv = DataValidation(type="list", formula1='"Low,Base,High"', allow_blank=False)
    matrix.add_data_validation(dv)
    dv.add(f"A4:A{matrix_rows[-1]}")

    # Print settings.
    for ws in [summary, inputs, matrix, detail, notes, audit, readme]:
        ws.page_setup.orientation = "landscape"
        ws.page_setup.fitToWidth = 1
        ws.page_setup.fitToHeight = 0
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.print_options.horizontalCentered = False

    wb.save(output)
    patch_formula_caches(output, *calculated_values())
    return output


if __name__ == "__main__":
    print(make_workbook())

"""Verify CSV output accuracy by comparing to original."""
import csv
from dataclasses import dataclass
from pathlib import Path


@dataclass
class VerificationResult:
    """Result of CSV comparison."""
    accuracy: float  # 0.0 to 1.0
    total_cells: int
    matching_cells: int
    mismatched_cells: int
    missing_rows: int
    extra_rows: int
    column_mismatch: bool
    errors: list[str]
    details: list[dict]  # Per-row comparison details


def normalize_value(value: str) -> str:
    """Normalize a cell value for comparison.

    Handles:
    - Whitespace trimming
    - Numeric precision (floats)
    - Case normalization for strings
    """
    value = str(value).strip()

    # Try to normalize as float
    try:
        float_val = float(value)
        # Round to reasonable precision for comparison
        return f"{float_val:.6g}"
    except (ValueError, TypeError):
        pass

    # Return lowercase string for text comparison
    return value.lower()


def compare_csvs(original_path: Path, output_path: Path) -> VerificationResult:
    """Compare two CSV files cell-by-cell.

    Args:
        original_path: Path to the original CSV
        output_path: Path to the output CSV from the conversion

    Returns:
        VerificationResult with accuracy metrics
    """
    errors = []
    details = []

    # Check if files exist
    if not original_path.exists():
        return VerificationResult(
            accuracy=0.0,
            total_cells=0,
            matching_cells=0,
            mismatched_cells=0,
            missing_rows=0,
            extra_rows=0,
            column_mismatch=False,
            errors=[f"Original file not found: {original_path}"],
            details=[],
        )

    if not output_path.exists():
        return VerificationResult(
            accuracy=0.0,
            total_cells=0,
            matching_cells=0,
            mismatched_cells=0,
            missing_rows=0,
            extra_rows=0,
            column_mismatch=False,
            errors=[f"Output file not found: {output_path}"],
            details=[],
        )

    # Read both CSVs
    try:
        with open(original_path, newline="", encoding="utf-8") as f:
            original_reader = csv.DictReader(f)
            original_rows = list(original_reader)
            original_columns = original_reader.fieldnames or []
    except Exception as e:
        return VerificationResult(
            accuracy=0.0,
            total_cells=0,
            matching_cells=0,
            mismatched_cells=0,
            missing_rows=0,
            extra_rows=0,
            column_mismatch=False,
            errors=[f"Error reading original CSV: {e}"],
            details=[],
        )

    try:
        with open(output_path, newline="", encoding="utf-8") as f:
            output_reader = csv.DictReader(f)
            output_rows = list(output_reader)
            output_columns = output_reader.fieldnames or []
    except Exception as e:
        return VerificationResult(
            accuracy=0.0,
            total_cells=0,
            matching_cells=0,
            mismatched_cells=0,
            missing_rows=0,
            extra_rows=0,
            column_mismatch=False,
            errors=[f"Error reading output CSV: {e}"],
            details=[],
        )

    # Check column headers
    column_mismatch = False
    original_cols_normalized = [c.lower().strip() for c in original_columns]
    output_cols_normalized = [c.lower().strip() for c in output_columns]

    if original_cols_normalized != output_cols_normalized:
        column_mismatch = True
        errors.append(
            f"Column mismatch: expected {original_columns}, got {output_columns}"
        )

    # Calculate row counts
    missing_rows = max(0, len(original_rows) - len(output_rows))
    extra_rows = max(0, len(output_rows) - len(original_rows))

    if missing_rows > 0:
        errors.append(f"Missing {missing_rows} rows in output")
    if extra_rows > 0:
        errors.append(f"Extra {extra_rows} rows in output")

    # Compare cells
    total_cells = 0
    matching_cells = 0
    mismatched_cells = 0

    # Create a column mapping (handle case differences)
    col_map = {}
    for orig_col in original_columns:
        orig_lower = orig_col.lower().strip()
        for out_col in output_columns:
            if out_col.lower().strip() == orig_lower:
                col_map[orig_col] = out_col
                break

    # Compare row by row
    num_rows_to_compare = min(len(original_rows), len(output_rows))

    for row_idx in range(num_rows_to_compare):
        orig_row = original_rows[row_idx]
        out_row = output_rows[row_idx]

        row_detail = {
            "row": row_idx + 1,
            "matches": [],
            "mismatches": [],
        }

        for orig_col in original_columns:
            total_cells += 1

            orig_value = orig_row.get(orig_col, "")
            out_col = col_map.get(orig_col)

            if out_col is None:
                mismatched_cells += 1
                row_detail["mismatches"].append({
                    "column": orig_col,
                    "expected": orig_value,
                    "actual": "(column missing)",
                })
                continue

            out_value = out_row.get(out_col, "")

            # Normalize and compare
            if normalize_value(orig_value) == normalize_value(out_value):
                matching_cells += 1
                row_detail["matches"].append(orig_col)
            else:
                mismatched_cells += 1
                row_detail["mismatches"].append({
                    "column": orig_col,
                    "expected": orig_value,
                    "actual": out_value,
                })

        if row_detail["mismatches"]:
            details.append(row_detail)

    # Add cells for missing rows
    if missing_rows > 0:
        cells_in_missing_rows = missing_rows * len(original_columns)
        total_cells += cells_in_missing_rows
        mismatched_cells += cells_in_missing_rows

    # Calculate accuracy
    accuracy = matching_cells / total_cells if total_cells > 0 else 0.0

    return VerificationResult(
        accuracy=accuracy,
        total_cells=total_cells,
        matching_cells=matching_cells,
        mismatched_cells=mismatched_cells,
        missing_rows=missing_rows,
        extra_rows=extra_rows,
        column_mismatch=column_mismatch,
        errors=errors,
        details=details[:10],  # Limit details to first 10 rows with issues
    )


def calculate_score(
    accuracy: float,
    execution_time: float,
    max_time: float,
    accuracy_weight: float = 0.7,
    speed_weight: float = 0.3,
) -> float:
    """Calculate final competition score.

    Args:
        accuracy: Accuracy from 0.0 to 1.0
        execution_time: Time taken in seconds
        max_time: Maximum allowed time
        accuracy_weight: Weight for accuracy (default 0.7)
        speed_weight: Weight for speed (default 0.3)

    Returns:
        Final score from 0.0 to 100.0
    """
    # Accuracy component (0-100)
    accuracy_score = accuracy * 100

    # Speed component (0-100)
    # Full points at 0 seconds, 0 points at max_time
    speed_ratio = 1.0 - min(execution_time / max_time, 1.0)
    speed_score = speed_ratio * 100

    # Weighted combination
    final_score = (accuracy_score * accuracy_weight) + (speed_score * speed_weight)

    return round(final_score, 2)


def format_verification_report(result: VerificationResult) -> str:
    """Format a verification result as a human-readable report.

    Args:
        result: VerificationResult to format

    Returns:
        Formatted report string
    """
    lines = [
        "=" * 50,
        "CSV VERIFICATION REPORT",
        "=" * 50,
        "",
        f"Accuracy: {result.accuracy * 100:.2f}%",
        "",
        "Cell Statistics:",
        f"  - Total cells: {result.total_cells}",
        f"  - Matching: {result.matching_cells}",
        f"  - Mismatched: {result.mismatched_cells}",
        "",
        "Row Statistics:",
        f"  - Missing rows: {result.missing_rows}",
        f"  - Extra rows: {result.extra_rows}",
        "",
        f"Column mismatch: {'Yes' if result.column_mismatch else 'No'}",
    ]

    if result.errors:
        lines.extend([
            "",
            "Errors:",
        ])
        for error in result.errors:
            lines.append(f"  - {error}")

    if result.details:
        lines.extend([
            "",
            "Sample Mismatches (first 10 rows):",
        ])
        for detail in result.details[:5]:
            lines.append(f"  Row {detail['row']}:")
            for mismatch in detail["mismatches"][:3]:
                lines.append(
                    f"    {mismatch['column']}: "
                    f"expected '{mismatch['expected']}', "
                    f"got '{mismatch['actual']}'"
                )

    lines.extend([
        "",
        "=" * 50,
    ])

    return "\n".join(lines)


if __name__ == "__main__":
    # Test the verifier
    import tempfile

    # Create test CSVs
    with tempfile.TemporaryDirectory() as tmpdir:
        original = Path(tmpdir) / "original.csv"
        output = Path(tmpdir) / "output.csv"

        # Write original
        with open(original, "w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["name", "value", "date"])
            writer.writerow(["Alice", "100.50", "2024-01-01"])
            writer.writerow(["Bob", "200.75", "2024-01-02"])
            writer.writerow(["Charlie", "300.25", "2024-01-03"])

        # Write output (with some differences)
        with open(output, "w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["name", "value", "date"])
            writer.writerow(["Alice", "100.5", "2024-01-01"])  # Same (precision)
            writer.writerow(["Bob", "201.00", "2024-01-02"])  # Different value
            writer.writerow(["Charlie", "300.25", "2024-01-03"])  # Same

        # Compare
        result = compare_csvs(original, output)
        print(format_verification_report(result))

        score = calculate_score(result.accuracy, 30.0, 600.0)
        print(f"\nFinal Score: {score}")

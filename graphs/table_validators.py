from graphs.models import AdjectiveTableLayout, TableData
from graphs.table_utils import (
    ADJECTIVE_COLUMN_COUNT,
    ADJECTIVE_OTHER_COLUMN_COUNT,
    ADVERB_COLUMN_COUNT,
    ADVERB_COLUMNS,
    ADVERB_DUAL_ADJECTIVE_MIN_ROWS,
    ADVERB_DUAL_ADVERB_MIN_ROWS,
    ADVERB_DUAL_MAX_ROWS,
    ADVERB_DUAL_TABLE_COUNT,
    ADVERB_EXPLANATION_SEPARATOR,
    NOUN_COLUMN_COUNT,
    require_adjective_layout,
    require_noun_layout,
)


def require_column_shape(table: TableData, count: int, entity: str) -> None:
    """Enforce one rectangular shape: exactly `count` headers and cells/row.

    `entity` is the capitalized table kind ("Noun", "Adverb", ...); it feeds
    both messages so every validator below reports the same wording.
    """
    if len(table.headers) != count:
        raise ValueError(
            f"{entity} table must have {count} columns, "
            f"got {len(table.headers)}"
        )
    for row in table.rows:
        if len(row.cells) != count:
            raise ValueError(
                f"Every {entity.lower()} table row must have {count} "
                f"cells, got {len(row.cells)}"
            )


def validate_noun_table(table: TableData) -> None:
    require_noun_layout(table.noun_table_layout)
    require_column_shape(table, NOUN_COLUMN_COUNT, "Noun")


def validate_adjective_layout(table: TableData) -> None:
    require_adjective_layout(table.adjective_table_layout)


def validate_adverb_table(table: TableData) -> None:
    """Validate a pure-adverb table: exactly 3 columns, dash-prefixed notes."""
    require_column_shape(table, ADVERB_COLUMN_COUNT, "Adverb")
    for row in table.rows:
        explanation = row.cells[ADVERB_COLUMNS["explanation"]] or ""
        translation, separator, note = explanation.partition(
            ADVERB_EXPLANATION_SEPARATOR
        )
        if not separator or not translation.strip() or not note.strip():
            raise ValueError(
                "Every adverb explanation cell must start with the fixed "
                "pattern '<translation> — <grammar note>', got "
                f"{explanation!r}"
            )


def validate_adverb_dual_tables(tables: list[TableData] | tuple[TableData, ...]) -> None:
    """
        Validate a dual-nature adverb/adjective pair: exactly two 3-col tables.
    """
    pair = list(tables)
    if len(pair) != ADVERB_DUAL_TABLE_COUNT:
        raise ValueError(
            "Dual adverb rules must yield exactly two tables "
            f"(adverb-use + adjective-use), got {len(pair)}"
        )
    adverb_table, adjective_table = pair
    validate_adverb_table(adverb_table)
    validate_adverb_table(adjective_table)
    if not ADVERB_DUAL_ADVERB_MIN_ROWS <= len(adverb_table.rows) <= ADVERB_DUAL_MAX_ROWS:
        raise ValueError(
            "Dual adverb-use table must have "
            f"{ADVERB_DUAL_ADVERB_MIN_ROWS}-{ADVERB_DUAL_MAX_ROWS} rows, "
            f"got {len(adverb_table.rows)}"
        )
    if not ADVERB_DUAL_ADJECTIVE_MIN_ROWS <= len(adjective_table.rows) <= ADVERB_DUAL_MAX_ROWS:
        raise ValueError(
            "Dual adjective-use table must have one row per inflected form "
            f"({ADVERB_DUAL_ADJECTIVE_MIN_ROWS}-{ADVERB_DUAL_MAX_ROWS} rows), "
            f"got {len(adjective_table.rows)}"
        )
    adverb_title = (adverb_table.title or "").strip()
    adjective_title = (adjective_table.title or "").strip()
    if not adverb_title or not adjective_title:
        raise ValueError("Dual adverb tables must both have titles")
    if adverb_title.lower() == adjective_title.lower():
        raise ValueError(
            "Dual adverb tables must have distinguished titles "
            f"(adverb-use vs adjective-use), got {adverb_title!r} twice"
        )
    if "adverb" not in adverb_title.lower():
        raise ValueError(
            "Dual adverb-use table title must mark the adverb use "
            f"('<rule> as adverb'), got {adverb_title!r}"
        )
    if "adjective" not in adjective_title.lower():
        raise ValueError(
            "Dual adjective-use table title must mark the adjective use "
            f"('<rule> as adjective'), got {adjective_title!r}"
        )


def validate_adjective_pair_table(table: TableData) -> None:
    """Validate an adjective pair table: a pair layout and 8-col shape.

    Accepts the four pair layouts (adj_number, adj_gender,
    adj_agreement_number, adj_agreement_gender). Rejects adj_other, which
    must use the 4-column other shape, and the classifier-only adj_agreement
    signal, which must never be persisted on a table.
    """
    layout = require_adjective_layout(table.adjective_table_layout)
    if layout in (AdjectiveTableLayout.adj_other, AdjectiveTableLayout.adj_agreement):
        raise ValueError(
            "Adjective pair tables must use a pair layout "
            "(adj_number, adj_gender, adj_agreement_number, "
            "adj_agreement_gender), got "
            f'"{layout.value}"'
        )
    require_column_shape(table, ADJECTIVE_COLUMN_COUNT, "Adjective")


def validate_adjective_other_table(table: TableData) -> None:
    """Validate an other-rules table: the adj_other layout and 4x4 shape."""
    require_adjective_layout(table.adjective_table_layout)
    if table.adjective_table_layout != AdjectiveTableLayout.adj_other:
        raise ValueError(
            "Other-rule adjective tables must set adjective_table_layout to "
            f'"{AdjectiveTableLayout.adj_other.value}", got '
            f'"{table.adjective_table_layout}"'
        )
    require_column_shape(table, ADJECTIVE_OTHER_COLUMN_COUNT, "Adjective other")

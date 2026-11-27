import json
from graphs.category_table_config import CATEGORY_CONFIG
from graphs.llm import llm
from graphs.models import FragmentationOutput, TableData, TableRow
from graphs.prompts import fragmentation_prompt
from graphs.states import GenerateTableState
from graphs.table_utils import (
    NOUN_COLUMN_COUNT,
    NOUN_FRAGMENT_TITLE_SEPARATOR,
    NOUN_SIDE_COLUMN_COUNT,
    split_pair_table,
)

fragmentation_llm = llm.with_structured_output(FragmentationOutput)
fragmentation_chain = fragmentation_prompt | fragmentation_llm

NOUN_SIDE_STARTS = (0, NOUN_SIDE_COLUMN_COUNT)


def _noun_side_fragments(table: dict) -> list[dict]:
    """Split an 8-column noun table into its two 4-column pair sides.

    Column positions are fixed by the noun layouts: the first four columns are
    singular or masculine, the last four are plural or feminine.
    """
    headers = table.get("headers", [])
    rows = table.get("rows", [])
    noun_table_layout = table.get("noun_table_layout")

    if len(headers) != NOUN_COLUMN_COUNT:
        raise ValueError(
            f"Noun table must have {NOUN_COLUMN_COUNT} columns to fragment, "
            f"got {len(headers)}"
        )
    for row in rows:
        if len(row.get("cells", [])) != NOUN_COLUMN_COUNT:
            raise ValueError(
                f"Every noun table row must have {NOUN_COLUMN_COUNT} cells to "
                f"fragment, got {len(row.get('cells', []))}"
            )

    fragments = []

    for fragment_id, start in enumerate(NOUN_SIDE_STARTS, start=1):
        end = start + NOUN_SIDE_COLUMN_COUNT
        side_headers = headers[start:end]
        side_title = (
            f"{table['title']}{NOUN_FRAGMENT_TITLE_SEPARATOR}{side_headers[0]}"
            if side_headers
            else table["title"]
        )
        fragment_rows = [
            TableRow(
                cells=row.get("cells", [])[start:end],
                row_position=row.get("row_position"),
            )
            for row in rows
        ]
        fragments.append(
            TableData(
                title=side_title,
                headers=side_headers,
                rows=fragment_rows,
                fragmented_table_id=fragment_id,
                noun_table_layout=noun_table_layout,
            ).model_dump()
        )

    return fragments


def _adjective_side_fragments(state: GenerateTableState) -> list[dict]:
    """Split each unified-flow general table into its two 4-column sides.

    The number table yields Singular/Plural fragments, the gender table yields
    Masculine/Feminine fragments. Ids run 1-4 across both tables so every
    fragment keeps a unique table number.
    """
    fragments = []
    for table in state.get("general_tables") or []:
        for fragment in split_pair_table(
            table, layout_field="adjective_table_layout", entity_name="Adjective"
        ):
            fragment["fragmented_table_id"] = len(fragments) + 1
            fragments.append(fragment)
    return fragments


def _fragmentation_result(
    state: GenerateTableState,
    *,
    should_fragment: bool,
    fragmented_tables: list[dict],
) -> GenerateTableState:
    """Build the node output: every exit shares this state shape."""
    return {
        **state,
        "should_fragment": should_fragment,
        "fragmented_tables": fragmented_tables,
    }


def generate_fragmented_tables_node(state: GenerateTableState) -> GenerateTableState:
    general_tables = state.get("general_tables") or []

    config = CATEGORY_CONFIG.get(state.get("word_category_slug") or "")
    if config is not None and config.never_fragments:
        return _fragmentation_result(
            state, should_fragment=False, fragmented_tables=[]
        )

    if state.get("word_category_slug") == "noun":
        return _fragmentation_result(
            state, should_fragment=True, fragmented_tables=_noun_side_fragments(general_tables[0]),
        )

    if state.get("word_category_slug") == "adjective":
        return _fragmentation_result(
            state, should_fragment=True, fragmented_tables=_adjective_side_fragments(state),
        )

    result: FragmentationOutput = fragmentation_chain.invoke({
        "table_json": json.dumps(general_tables[0], indent=2),
    })

    return _fragmentation_result(
        state, should_fragment=result.should_fragment, fragmented_tables=[t.model_dump() for t in result.tables],
    )

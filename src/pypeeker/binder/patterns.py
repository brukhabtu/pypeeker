"""Visitor for ``match`` statements: what a ``case`` pattern binds and reads.

A pattern is not an expression, and tree-sitter-python gives it its own node
types, so the generic walk in :func:`pypeeker.binder.binder.visit_node` would
read every identifier in it as a bare name. The rules a pattern follows:

* a ``dotted_name`` with one part is a capture (``case x:``) and binds ``x``;
  with more than one part it is a value pattern (``case Color.RED:``) and reads
  the chain, the same as the expression ``Color.RED``;
* the class of a ``class_pattern`` and a dotted key of a ``dict_pattern`` are
  always read, even with one part;
* the keyword of a ``keyword_pattern`` (``x=`` in ``Point(x=0)``) names an
  attribute of the subject and is neither a read nor a binding;
* the target of ``as``, ``*rest`` and ``**rest`` is bound.

Bindings are declared in the enclosing scope before the guard and the body are
visited, so a use of a capture in either resolves to it.
"""

from __future__ import annotations

from tree_sitter import Node

from pypeeker.binder.assignments import declare_variable
from pypeeker.binder.references import emit_dotted_name_reference
from pypeeker.binder.state import BinderState


def visit_match_statement(state: BinderState, node: Node) -> None:
    """Visit the subject, then each ``case`` clause's pattern, guard and body."""
    from pypeeker.binder.binder import visit_node  # see pypeeker.binder docstring

    for child in node.children:
        if child.type == "block":
            for clause in child.children:
                if clause.type == "case_clause":
                    _visit_case_clause(state, clause)
                else:
                    visit_node(state, clause)
        else:
            visit_node(state, child)


def _visit_case_clause(state: BinderState, node: Node) -> None:
    from pypeeker.binder.binder import visit_node  # see pypeeker.binder docstring

    for child in node.children:
        if child.type == "case_pattern":
            _visit_pattern(state, child)
        else:
            visit_node(state, child)


def _visit_pattern(state: BinderState, node: Node) -> None:
    match node.type:
        case "dotted_name":
            _visit_dotted_pattern(state, node)
        case "class_pattern":
            _visit_class_pattern(state, node)
        case "keyword_pattern":
            _visit_keyword_pattern(state, node)
        case "dict_pattern":
            _visit_dict_pattern(state, node)
        case "as_pattern" | "splat_pattern":
            _visit_binding_pattern(state, node)
        case _:
            for child in node.children:
                _visit_pattern(state, child)


def _visit_dotted_pattern(state: BinderState, node: Node) -> None:
    parts = [child for child in node.children if child.type == "identifier"]
    if len(parts) == 1:
        declare_variable(state, parts[0], parts[0].text.decode("utf-8"))
    else:
        emit_dotted_name_reference(state, node)


def _visit_class_pattern(state: BinderState, node: Node) -> None:
    for child in node.children:
        if child.type == "dotted_name":
            emit_dotted_name_reference(state, child)
        else:
            _visit_pattern(state, child)


def _visit_keyword_pattern(state: BinderState, node: Node) -> None:
    # The first identifier is the keyword; everything after ``=`` is a pattern.
    for child in node.children[1:]:
        _visit_pattern(state, child)


def _visit_dict_pattern(state: BinderState, node: Node) -> None:
    for index, child in enumerate(node.children):
        if child.type == "dotted_name" and node.field_name_for_child(index) == "key":
            emit_dotted_name_reference(state, child)
        else:
            _visit_pattern(state, child)


def _visit_binding_pattern(state: BinderState, node: Node) -> None:
    # ``<pattern> as name``, ``*name`` and ``**name``: the bare identifier child
    # is the target; ``_`` is its own node type and binds nothing.
    for child in node.children:
        if child.type == "identifier":
            declare_variable(state, child, child.text.decode("utf-8"))
        else:
            _visit_pattern(state, child)

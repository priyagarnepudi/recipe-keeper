"""Grocery output for the last saved plan; generated without AI or extra planning inputs."""
import csv
import io

import streamlit as st

from groceries.aggregate import build_grocery_list, format_amount
from groceries.preferences import CATEGORIES, apply_preferences, item_key
from groceries.storage import ManualItem, load_preferences, save_preferences
from groceries.pantry import parse_names, partition_pantry, save_pantry


def render(plan, recipes):
    st.subheader("Weekly grocery list")
    st.caption("Based on the last saved plan and current saved ingredient data. Each recipe appearance contributes its original quantities once. Pantry matches are set aside for a quantity check; no stock quantities, leftovers or serving scaling are calculated.")
    if not plan.slots:
        st.info("No meals saved for this week. You can still add shopping items manually.")
    result = build_grocery_list(plan, recipes)
    monday = plan.week_start
    preferences = load_preferences(monday)
    with st.expander("Pantry ingredients for this week", expanded=not bool(preferences.pantry_ingredients)):
        st.caption("Enter ingredient names, separated by commas or new lines. Saving replaces this week's pantry and resets its To buy overrides. No AI call is needed. Stock isn't carried to other weeks automatically.")
        with st.form(f"pantry_{monday}"):
            pantry_text = st.text_area("Already in my pantry", value="\n".join(preferences.pantry_ingredients), max_chars=12000)
            if st.form_submit_button("Save pantry"):
                try:
                    save_pantry(monday, parse_names(pantry_text))
                except ValueError:
                    st.error("Use up to 100 ingredient names, each no longer than 120 characters.")
                else:
                    preferences = load_preferences(monday)
                    st.success("Pantry saved for this week. Check quantities before shopping.")
    st.markdown("**Already in stock?**")
    st.caption("Optional exclusions save automatically for this week. Matching is conservative; ambiguous names stay visible. Oils excludes named cooking oils, not butter. Cooking water never excludes pasta itself.")
    for column, (category, label) in zip(st.columns(4), CATEGORIES.items()):
        key = f"groceries_hide_{monday}_{category}"
        if key not in st.session_state:
            st.session_state[key] = category in preferences.hidden_categories
        column.checkbox(label, key=key, on_change=toggle_category, args=(monday, category, key))
    with st.form(f"manual_grocery_{monday}", clear_on_submit=True):
        name = st.text_input("Add an item", max_chars=300, placeholder="e.g. salt")
        amount = st.text_input("Amount or note (optional)", max_chars=100, placeholder="e.g. 1 packet")
        if st.form_submit_button("Add to shopping list"):
            try:
                manual = ManualItem(name=name, amount=amount)
                preferences.manual_items.append(manual)
                save_preferences(monday, preferences)
            except ValueError:
                st.error("Enter an item name before adding it.")
            else:
                st.success("Manual item added. It stays included even when its category is hidden.")
    if preferences.manual_items:
        st.markdown("**Your added items — always To buy**")
        for manual in preferences.manual_items:
            text, remove = st.columns([5, 1])
            text.write(f"{manual.name} — {manual.amount or 'quantity not specified'}")
            if remove.button("Remove", key=f"remove_{monday}_{manual.id}"):
                preferences.manual_items = [item for item in preferences.manual_items if item.id != manual.id]
                save_preferences(monday, preferences)
                st.rerun()
    unfiltered = result
    # Explicit To buy overrides also override category exclusions.
    filter_preferences = preferences.model_copy(update={"restored_keys": preferences.restored_keys | preferences.pantry_buy_keys})
    result, excluded = apply_preferences(result, filter_preferences)
    with st.expander(f"Excluded items ({len(excluded)})"):
        if not excluded:
            st.caption("No recipe ingredients excluded.")
        for key, category, kind, item in excluded:
            name = item.name if kind == "item" else item.original
            detail = format_amount(item.low, item.high, item.unit) if kind == "item" else "Unquantified / needs review"
            text, restore = st.columns([5, 1])
            text.write(f"{name} — {detail} · {CATEGORIES[category]}")
            if restore.button("Restore", key=f"restore_{monday}_{key}"):
                preferences.restored_keys.add(key)
                save_preferences(monday, preferences)
                st.rerun()
        restored = [(kind, item) for kind, items in [("item", unfiltered.items), ("review", unfiltered.review)] for item in items if item_key(item, kind) in preferences.restored_keys]
        for kind, item in restored:
            key = item_key(item, kind)
            name = item.name if kind == "item" else item.original
            if st.button(f"Apply exclusion again: {name}", key=f"unrestore_{monday}_{key}"):
                preferences.restored_keys.discard(key)
                save_preferences(monday, preferences)
                st.rerun()
    result, already_have = partition_pantry(result, preferences)
    st.markdown(f"**Already have—check quantity ({len(already_have)})**")
    st.caption("Pantry matching uses exact names and explicit aliases, retaining forms such as tomato paste. Amounts shown are recipe requirements, not stock balances. Review notes still apply.")
    for key, kind, item in already_have:
        name = item.name if kind == "item" else item.original
        amount = format_amount(item.low, item.high, item.unit) if kind == "item" else item.reason
        text, move = st.columns([5, 1])
        text.write(f"{name} — {amount}")
        text.caption("Contributing meals: " + " | ".join(item.sources))
        if move.button("Move to To buy", key=f"pantry_buy_{monday}_{key}"):
            preferences.pantry_buy_keys.add(key)
            save_preferences(monday, preferences)
            st.rerun()
    for kind, items in [("item", unfiltered.items), ("review", unfiltered.review)]:
        for item in items:
            key = item_key(item, kind)
            if key in preferences.pantry_buy_keys:
                name = item.name if kind == "item" else item.original
                if st.button(f"Mark as already have: {name}", key=f"pantry_have_{monday}_{key}"):
                    preferences.pantry_buy_keys.discard(key)
                    save_preferences(monday, preferences)
                    st.rerun()
    st.markdown("**To buy**")
    st.caption("Totals combine identical names and preparation. Supported conversions: 1 US tbsp = 3 tsp; metric mass/volume; 1 lb = 16 oz by weight. Cups never convert to grams.")
    for warning in result.warnings:
        st.warning(warning)
    if result.review or result.warnings:
        st.warning("This list needs review before shopping. Quantified totals do not include the uncertain lines below, and source recipe warnings may indicate missing ingredients.")
    rows = [{
        "Ingredient": item.name,
        "Amount": format_amount(item.low, item.high, item.unit),
        "Preparation": item.preparation,
        "Contributing meals": "\n".join(item.sources),
    } for item in result.items]
    if rows:
        st.dataframe(rows, hide_index=True)
    else:
        st.info("No quantified recipe items remain on this shopping list. Check exclusions and review items below.")
    st.markdown(f"**Needs review ({len(result.review)})**")
    if result.review:
        st.dataframe([{
            "Original ingredient / recipe": item.original,
            "Reason": item.reason,
            "Appearances": len(item.sources),
            "Contributing meals": "\n".join(item.sources),
        } for item in result.review], hide_index=True)
    else:
        st.caption("No unresolved ingredient lines were found. Check any source warnings above.")
    st.download_button("Download grocery list (CSV)", export_csv(result, preferences.manual_items, already_have), file_name=f"groceries-{plan.week_start.isoformat()}.csv", mime="text/csv")


def export_csv(result, manual_items=(), already_have=()):
    # Export uncertain rows too: the downloaded list must not hide unresolved needs.
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["Status", "Ingredient or original line", "Amount", "Preparation / review reason", "Contributing meals"])
    for item in result.items:
        writer.writerow(["Quantified", item.name, format_amount(item.low, item.high, item.unit), item.preparation, " | ".join(item.sources)])
    for item in result.review:
        writer.writerow(["Needs review", item.original, f"Check each of {len(item.sources)} appearance(s)", item.reason, " | ".join(item.sources)])
    for manual in manual_items:
        writer.writerow(["Manual", manual.name, manual.amount or "Quantity not specified", "Added manually; always included", ""])
    for _, kind, item in already_have:
        name = item.name if kind == "item" else item.original
        amount = format_amount(item.low, item.high, item.unit) if kind == "item" else "Quantity needs review"
        note = item.preparation if kind == "item" else item.reason
        writer.writerow(["Already have—check quantity", name, amount, "Recipe requirement; stock quantity not checked. " + note, " | ".join(item.sources)])
    for warning in result.warnings:
        writer.writerow(["Source warning", "", "", warning, ""])
    return buffer.getvalue()


def toggle_category(monday, category, key):
    preferences = load_preferences(monday)
    if st.session_state[key]:
        preferences.hidden_categories.add(category)
    else:
        preferences.hidden_categories.discard(category)
    save_preferences(monday, preferences)

"""Read-only, perception-limited personal information for public NPC views."""
from ..combat_attributes import engraving_origin, read
from ..content_registry import ITEM_CATALOG
from ..cultivation_coordinates import rank_for
from ..reputation import npc_reputation
from ..spatial_people import accessible
from ..traits import public as personal_traits
from .trait_study import source_name
from .npc_gear import combat_artifacts
from .npc_concealment import concealed_rank


def _disclosure(game, owner):
    if owner is None or not accessible(game, owner) or not read(owner, "alive", True):
        return 0
    from ..person_assignments import deployment_assignment
    deployment = deployment_assignment(game, read(owner, "id"))
    if deployment and not deployment.get("observed"):
        return 0
    realm = read(owner, "realm_index", 0)
    if game.player.divine_sense_rank >= rank_for(realm, read(owner, "layer", 1)):
        return 4
    if concealed_rank(owner) is not None:
        return 0
    gap = realm - game.player.realm_index
    if gap <= 0:
        return 4
    fame = (npc_reputation(owner.get("id"), owner.get("tribulation_count", 0))
            if isinstance(owner, dict) else owner.reputation)
    return min(4, max(0, 2 - gap) + fame // 25)


def _traits(game, owner):
    if read(owner, "trait_state") is None:
        return None
    rows = personal_traits(owner)
    for row in rows:
        row["source_names"] = [source_name(game, owner, key) for key in row["sources"]]
        if any(key.startswith("NPC1T_") for key in row["sources"]):
            row.pop("sources")
    return rows


def visible_traits(game, owner):
    return _traits(game, owner) if _disclosure(game, owner) >= 4 else None


def known_profile(game, owner):
    from .npc_techniques import public as learned
    tier = _disclosure(game, owner)
    result = dict(artifacts=None, techniques=None, valuables=None, traits=None)
    if tier >= 1:
        equipment = combat_artifacts(owner, include_inactive=True)
        result["artifacts"] = [read(item, "name") for item in equipment]
        state = game.tianji_state
        identified = {key: holder for key, holder in state.get("holders", {}).items()
                      if holder.get("npc_id") == read(owner, "id") and state.get("knowledge", {}).get(key, 0) >= 5}
        if identified:
            from .tianji_system import tianji_content_available
            if tianji_content_available():
                for artifact in state["artifacts"]:
                    holder = identified.get(artifact["id"])
                    if holder:
                        label = "仿品" if holder["kind"] == "replica" else "真体"
                        result["artifacts"].append(f"{artifact['name']}（{label}）")
    if tier >= 2:
        main = read(owner, "main_technique_id")
        result["techniques"] = [dict(name=t["name"], level=t["level"], main=t["id"] == main)
                                for t in learned(game, owner)]
    if tier >= 3:
        item = ITEM_CATALOG.get(read(owner, "treasure_item_id"))
        result["valuables"] = [item.name] if item and not read(owner, "treasure_looted", False) else []
    if tier >= 4:
        result["traits"] = _traits(game, owner)
        from ..trait_repertoires import engraving_description
        from ..content_registry import source_trait
        markings = []
        for item in combat_artifacts(owner):
            origin = engraving_origin(item)
            recipe = source_trait("artifact", origin)
            marking = f"「{recipe.name}」{recipe.description}" if recipe else engraving_description(origin)
            if marking:
                markings.append(f"{read(item, 'name')} · {marking}" if len(equipment) > 1 else marking)
        if markings:
            result["engraving"] = " ".join(markings)
    return result


def _project(row, profile):
    # Relationship snapshots and roster rows may start as detached save records.
    for key in ("loadout_version", "trait_state", "family_traits", "main_technique_id", "technique_levels",
                "technique_slots", "duel_technique_ids", "combat_artifact_id",
                "treasure_item_id", "treasure_looted"):
        row.pop(key, None)
    row["known_profile"] = profile
    row["traits"] = profile["traits"]
    if "main_technique_name" in row or "main_technique_level" in row:
        main = next((t for t in profile["techniques"] or () if t["main"]), {})
        row.update(main_technique_name=main.get("name"), main_technique_level=main.get("level"))
    for key, section in (("treasure_name", "valuables"), ("combat_artifact_name", "artifacts")):
        if key in row:
            row[key] = next(iter(profile[section] or ()), None)
    if "learned_techniques" in row:
        row["learned_techniques"] = profile["techniques"]
    if row.get("portrait"):
        row["portrait"] = dict(row["portrait"], traits=profile["traits"], known_profile=profile)
    return row


def attach_to_views(game, view):
    """Decorate detached public rows. Resolve each person's current state once per view."""
    from ..relationship_records import find_person

    children = {child["id"]: child for child in game.player.offspring}
    unknown = known_profile(game, None)
    directory = {row["id"]: row for row in [*view["world_npcs"], *view["faction"].get("roster", [])]
                 if not row.get("is_player") and "known_profile" in row}
    cache = {identity: row["known_profile"] for identity, row in directory.items()}

    def person(row, identity=None):
        if not isinstance(row, dict) or row.get("is_player") or row.get("player") is True:
            return row
        identity = identity or row.get("npc_id") or row.get("id")
        if not identity or identity == "player":
            return row
        row = dict(row)
        if not row.get("name") and (row.get("holder_name") or row.get("owner_name")):
            row["name"] = row.get("holder_name") or row["owner_name"]
        masked = (row.get("present") is False or row.get("alive") is False
                  or row.get("identity_known") is False or row.get("perceived_alive") is False
                  or row.get("world", True) is None or row.get("same_world") is False
                  or (row.get("cultivation_concealment") or {}).get("revealed") is False)
        observed = directory.get(identity, {})
        if not masked and (observed.get("cultivation_concealment") or {}).get("revealed") is False:
            masked = True
            for key in ("realm_name", "realm_index", "layer", "combat_power", "cultivation_ranks"):
                if key in row:
                    row[key] = observed.get(key)
        if not masked and identity not in cache:
            owner = find_person(game, identity, include_inactive=True) or children.get(identity)
            cache[identity] = known_profile(game, owner)
        return _project(row, unknown if masked else cache[identity])

    def groups(container, *keys):
        for key in keys:
            if isinstance(container.get(key), list):
                container[key] = [person(row) for row in container[key]]

    def single(container, key):
        if container.get(key):
            container[key] = person(container[key])

    player = view["player"]
    for key in ("master", "dao_companion"):
        single(player, key)
    groups(player, "disciples", "disciple_requests", "dao_friends", "concubines", "offspring", "prisoners")
    groups(view, "world_npcs", "dao_friends", "party")
    single(view, "dao_companion")
    groups(view["family"], "roster", "offspring")
    groups(view["faction"], "roster")
    groups(view["spirit_ranking"], "entries")
    groups(view["personal_relations"], "high", "low")
    groups(view["concubine_system"], "concubines")
    groups(view["demonic_system"], "prisoners")
    school = view["mentorship"]
    groups(school, "disciples", "peers")
    if school.get("master"):
        single(school["master"], "teacher_portrait")
    avatar = view["mentorship_advanced"].get("avatar")
    if avatar:
        single(avatar, "portrait")
    for section in view["intrigue_system"].get("sections", []):
        groups(section, "members", "guests")
        section["prison"] = [person(row, row.get("prisoner_id")) for row in section.get("prison", [])]
    for doctrine in view["sage_system"].get("doctrines", []):
        groups(doctrine, "members")
    status = view["concubine_system"].get("status")
    if status:
        view["concubine_system"]["status"] = person(status, status.get("owner_id"))
    for puppet in view["demonic_system"].get("puppets", []):
        if puppet.get("type") == "living" and puppet.get("source_npc_id"):
            puppet.update(person(puppet, puppet["source_npc_id"]))
    for war in view["war_system"].get("wars", []):
        groups(war.get("roster", {}), "attacker", "defender")
    scene = view["spatial"].get("scene") or {}
    groups(scene, "npcs")
    society = scene.get("society") or {}
    for organization in [*society.get("sects", []), *society.get("families", [])]:
        groups(organization, "members")
    institution = view["upper_institution"]
    groups(institution, "people")
    groups(institution.get("court") or {}, "seats")
    court = view["heavenly_court"]
    for office in court.get("offices", []):
        holder = office.get("holder")
        if holder:
            office["holder"] = person(holder, holder.get("holder_id"))
    bureaus = court.get("bureaus") or {}
    groups(bureaus, "staff", "candidates")
    for case in (bureaus.get("inspection") or {}).get("cases", []):
        groups(case, "reviewers")

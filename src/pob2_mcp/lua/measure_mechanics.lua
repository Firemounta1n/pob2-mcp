-- Read MAIN after prepareAnalysis has resolved the weapon, effect, part and conditions.
-- Do not switch to CALCS or infer a skill from the first gem in the group.
function mechanics.report(b)
    local env,out=b.calcsTab.mainEnv,b.calcsTab.mainOutput
    local active=env.player.mainSkill
    local effect=active.activeEffect
    local flags=(effect.statSet and effect.statSet.skillFlags) or {}
    local data,types=active.skillData or {},active.skillTypes or {}
    local grantedTypes=effect.grantedEffect.skillTypes or {}
    local function hasType(key)
        local id=SkillType[key]
        return not not (id and (types[id] or grantedTypes[id]))
    end
    local group=b.skillsTab.socketGroupList[b.mainSocketGroup]
    local traits={
        available=false,hit=not not flags.hit,attack=not not flags.attack,spell=not not flags.spell,
        throwsTrap=hasType("ThrowsTrap"),triggeredByTrap=hasType("TriggeredByTrap"),
        sustained=hasType("Sustained"),channel=hasType("Channel"),
        mine=not not flags.mine,
        totem=not not (flags.totem or hasType("UsedByTotem") or hasType("SummonsTotem")),
        minion=env.minion~=nil,showBurst=not not out.ShowBurst,
        triggerable=not not types[SkillType.Triggerable],
        triggered=not not (types[SkillType.Triggered] or types[SkillType.InbuiltTrigger]
            or data.triggeredByUnique or data.triggered or effect.grantedEffect.triggered
            or (effect.srcInstance and effect.srcInstance.triggered) or active.triggeredBy
            or out.SkillTriggerRate~=nil),
    }
    traits.trap=not not (flags.trap or traits.throwsTrap or traits.triggeredByTrap)
    traits.proxy=not not (traits.trap or traits.mine or traits.totem or types[SkillType.UsedByProxy]
        or types[SkillType.OtherThingUsesSkill])
    if traits.showBurst then
        traits.simultaneousHits=(flags.bothWeaponAttack and data.doubleHitsWhenDualWielding) and 2 or 1
    end
    local result={traits=traits,effects={}}
    if not group or active.socketGroup~=group then return result end
    for _,other in ipairs(group.displaySkillList or {}) do
        local granted=other.activeEffect and other.activeEffect.grantedEffect
        if granted and granted.name then table.insert(result.effects,granted.name) end
    end
    if group.enabled and effect.enabled~=false and effect.statSet and effect.statSet.skillFlags then
        local fact=mechanics.rotation(b)
        traits.available=fact.available
        local facts={glory=fact.glory,cannotConsumeCharges=fact.cannotConsumeCharges}
        for _,key in ipairs({"requires","consumes","produces","blocked","blockedDuring"}) do
            if fact[key] and next(fact[key]) then facts[key]=fact[key] end
        end
        if fact.glory then facts.banner=fact.banner end
        if next(facts) then result.facts=facts end
    end
    return result
end

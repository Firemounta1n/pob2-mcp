-- Synthetic cases use unrelated group numbers and no real gem or class names.
local SkillTypeNames={"AppliesParried","SkillConsumesParried","GeneratesCharges",
    "SkillConsumesPowerChargesOnUse","Triggered","Melee","EmpowersOtherSkill"}
SkillType={}
for id,label in ipairs(SkillTypeNames) do SkillType[label]=id end

local groups,skills={},{}
local function add(name,labels,constants)
    local group={enabled=true,set1=true,usingSkillSet=1}
    table.insert(groups,group)
    local set={constantStats=constants}
    local effect={grantedEffect={name=name},statSet={statSet=set,skillFlags={hit=true}}}
    local s={activeEffect=effect,socketGroup=group,skillTypes={},effectList={effect}}
    for _,label in ipairs(labels) do s.skillTypes[SkillType[label]]=true end
    table.insert(skills,s)
    return s
end

local consume=add("A",{"SkillConsumesPowerChargesOnUse"},{
    {"active_skill_requires_X_power_charges",1},
    {"cannot_gain_power_charges_during_skill",1}})
local gain=add("B",{"SkillConsumesParried","GeneratesCharges"},{})
local mark=add("C",{"AppliesParried"},{})
gain.activeEffect.level=2
local selected=gain.activeEffect.statSet.statSet
selected.stats={"consume_parry_debuff_on_hit_to_gain_X_power_charges"}
selected.levels={{1},{4}}
local player={activeSkillList=skills,mainSkill=consume}
local out={PowerChargesMax=3,PowerChargesMin=0}
local env={player=player,weaponSet=1}
local b={skillsTab={socketGroupList=groups},calcsTab={mainEnv=env,mainOutput=out},
    configTab={varControls={overridePowerCharges=true},input={}}}
local check={type="check",adjustable=true}
local index={usePowerCharges=check,parryActive=check,enemyIsBoss={},conditionEnemyIgnited=check,
    conditionTriggeredSkillRecently=check,conditionCritRecently=check}
local function plan(name,overrides)
    local graph=mechanics.inspect(b,index,{})
    return profilePlan(index,graph,name,overrides)
end

local boss=assert(plan("boss"))
assert(boss.settings.overridePowerCharges==1 and boss.settings.parryActive==false)
assert(boss.setup.PowerCharges[1].skill=="C" and boss.setup.PowerCharges[2].skill=="B")
assert(not mechanics.checkSources(boss,b))
assert(plan("burst").settings.overridePowerCharges==3)
assert(mechanics.check(boss,{PowerCharges=1,PowerChargesMax=3,RemovablePowerCharges=0})=="unmet_PowerCharges")
assert(not mechanics.check(boss,{PowerCharges=1,PowerChargesMax=3,RemovablePowerCharges=1}))
assert(plan("baseline").warnings[1] and not plan("baseline").settings.usePowerCharges)
assert(not plan("burst",{overridePowerCharges=4}))
assert(not plan("burst",{overridePowerCharges=2,usePowerCharges=false}))
assert(plan("burst",{overridePowerCharges=2}).settings.usePowerCharges)
assert(not plan("burst",{parryActive=true}).settings.usePowerCharges)
assert(not plan("burst",{usePowerCharges=false}).settings.usePowerCharges)
out.PowerChargesMin=1
assert(plan("boss").settings.overridePowerCharges==2)
out.PowerChargesMin=3
assert(not plan("boss").settings.usePowerCharges)
out.PowerChargesMin=0
mark.socketGroup.set1=false
assert(mechanics.checkSources(boss,b)=="lost_source_Parried")
assert(not plan("boss").settings.usePowerCharges)
mark.socketGroup.set1=true
mark.socketGroup.enabled=false
assert(not plan("boss").settings.usePowerCharges)
mark.socketGroup.enabled=true
gain.disableReason="no weapon"
assert(not plan("boss").settings.usePowerCharges)
gain.disableReason=nil
player.mainSkill=gain
local before=plan("boss")
assert(before.settings.parryActive and not before.settings.usePowerCharges)

-- A nonzero chance is insufficient. Neither a minion nor a proxy may
-- transfer its own results to the player. A manual false wins.
out.IgniteChance=15
assert(not plan("mapping").settings.conditionEnemyIgnited)
out.IgniteChance=100
out.CritChance=100
gain.skillTypes[SkillType.Triggered]=true
local repeated=plan("mapping").settings
assert(repeated.conditionCritRecently and repeated.conditionEnemyIgnited and repeated.conditionTriggeredSkillRecently)
assert(plan("mapping",{conditionEnemyIgnited=false}).settings.conditionEnemyIgnited==false)
env.minion={}
assert(not plan("burst").settings.conditionEnemyIgnited)
env.minion=nil
gain.activeEffect.statSet.skillFlags.totem=true
assert(not plan("burst").settings.conditionCritRecently)
return "ok"

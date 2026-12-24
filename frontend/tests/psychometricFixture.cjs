// Source-faithful fictional fixture. This is plumbing test data, not an assessment.
const source = require("../../backend/psychometric_demo_source.json").layers.find(x => x.layer === "foundation");
const items = source.items.map(item => ({id:item.id,part:item.part,stem:item.stem,...(item.part === "A" ? {options:item.options.map(option => ({id:option.id,text:option.text}))} : {})}));
const responses = source.items.map(item => ({item_id:item.id,value:item.part === "A" ? "C" : item.part === "B" ? (item.pattern === "Demo Judge" ? 2 : 1) : "Fictional response"}));
const dimensions = source.items.filter(item => item.part === "A").map(item => ({item_id:item.id,dimension:item.dimension,score:3}));
const patterns = source.items.filter(item => item.part === "B").map(item => ({pattern:item.pattern,rating:item.pattern === "Demo Judge" ? 2 : 1,band:"Low"}));
const leadership = {raw_score:30,core_index:66.67,comparison_index:6.67,band:"Solid",dimensions};
const base = {schema_version:1,source:"FICTIONAL DEMONSTRATION ONLY — not an assessment",source_version:"fictional-demo-v1",layer:"foundation",validity:"Fictional demonstration only; not validated; not for hiring",leadership};
const demoLeadership = {...base,saboteur:null};
const demoIntegrated = {...base,saboteur:{judge:{rating:2,band:"Low"},patterns,top_patterns:[],ties_unresolved:false,no_dominant_pattern:true,confidence:"Indicative"}};
module.exports = {items,responses,demoLeadership,demoIntegrated};

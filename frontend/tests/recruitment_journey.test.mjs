import assert from "node:assert/strict";
import { webcrypto } from "node:crypto";
import { test } from "node:test";
import { recruitmentJourneyStore } from "../components/recruitmentJourney.js";

const id=n=>`10000000-0000-4000-8000-${String(n).padStart(12,"0")}`;
const scope={ownerId:id(1),clientId:id(2),jobId:id(3)};
function memory() {const items=new Map();return {items,getItem:key=>items.get(key)??null,setItem:(key,value)=>items.set(key,value)};}

test("journey recovery stores only an allowlisted section in a hashed job scope",async()=>{
  const storage=memory(), store=await recruitmentJourneyStore(scope,{storage,crypto:webcrypto});
  assert.equal(store.read(),null);store.write("comparison");assert.equal(store.read(),"comparison");
  const [key,value]=[...storage.items.entries()][0];assert.match(key,/^recruitment-journey:v1:[0-9a-f]{64}$/);
  assert.equal(value,"comparison");assert.ok(!key.includes(scope.jobId));
  const other=await recruitmentJourneyStore({...scope,jobId:id(4)},{storage,crypto:webcrypto});assert.equal(other.read(),null);
  const otherOwner=await recruitmentJourneyStore({...scope,ownerId:id(5)},{storage,crypto:webcrypto});assert.equal(otherOwner.read(),null);
  assert.throws(()=>store.write("candidate@example.test"),/Invalid/);
  storage.items.set(key,"tampered");assert.equal(store.read(),null);
});

test("journey recovery rejects invalid scopes and propagates blocked storage",async()=>{
  const storage=memory();await assert.rejects(recruitmentJourneyStore({...scope,jobId:"invalid"},{storage,crypto:webcrypto}));
  const denied={getItem(){throw new Error("blocked");},setItem(){throw new Error("blocked");}};
  const store=await recruitmentJourneyStore(scope,{storage:denied,crypto:webcrypto});
  assert.throws(()=>store.read());assert.throws(()=>store.write("apply"));
});

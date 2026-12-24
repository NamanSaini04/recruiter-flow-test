// Only a scoped opaque invitation ID and release version survive a reload.
const UUID=/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const valid=x=>x&&typeof x==="object"&&Object.keys(x).sort().join(",")==="id,version"&&UUID.test(x.id)&&Number.isSafeInteger(x.version)&&x.version>0&&x.version<=2147483647;
export async function managerAttemptStore({ownerId,clientId,jobId}){
  if(![ownerId,clientId,jobId].every(x=>typeof x==="string"&&UUID.test(x)))throw Error("Recovery unavailable.");
  const storage=globalThis.sessionStorage,crypto=globalThis.crypto;
  if(!storage||!crypto?.subtle||!crypto?.randomUUID)throw Error("Recovery unavailable.");
  const digest=await crypto.subtle.digest("SHA-256",new TextEncoder().encode(["manager-invitation-v1",ownerId.toLowerCase(),clientId.toLowerCase(),jobId.toLowerCase()].join(":")));
  const key="manager-invitation:v1:"+Array.from(new Uint8Array(digest),x=>x.toString(16).padStart(2,"0")).join("");
  function read(){const raw=storage.getItem(key);if(raw===null)return null;const value=JSON.parse(raw);if(!valid(value))throw Error("Recovery unavailable.");return value;}
  function reserve(version){if(read())throw Error("Resolve the unconfirmed invitation first.");const value={id:crypto.randomUUID(),version};if(!valid(value))throw Error("Recovery unavailable.");storage.setItem(key,JSON.stringify(value));const saved=read();if(!saved||saved.id!==value.id||saved.version!==version)throw Error("Recovery unavailable.");return saved;}
  function clear(value){const saved=read();if(!saved||!valid(value)||saved.id!==value.id||saved.version!==value.version)throw Error("Recovery unavailable.");storage.removeItem(key);if(read()!==null)throw Error("Recovery unavailable.");}
  return {read,reserve,clear};
}

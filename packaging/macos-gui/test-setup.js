const assert=require("node:assert/strict");
const {stageFromLog,modeForIndex}=require("./setup.js");
assert.deepEqual(stageFromLog("Validating package","full",0),{step:0,total:6,label:"Checking installer resources"});
assert.equal(stageFromLog("[2/6] Installing system packages\n[3/6] Installing Python","full",0).step,3);
assert.equal(stageFromLog("long download without marker","full",5).step,5);
assert.equal(stageFromLog("[6/6] Creating launcher","full",5).step,6);
assert.equal(stageFromLog("Installing Stemulate 0.1.11","update",1).step,2);
assert.equal(stageFromLog("Verified Stemulate 0.1.11","update",2).step,3);
assert.equal(stageFromLog("rolling tail","update",3).step,3);
console.log("Setup stage parser passed.");

assert.deepEqual([0,1,2].map(i=>modeForIndex(true,i)),["update","full","force"]);
assert.deepEqual([0,1].map(i=>modeForIndex(false,i)),["full","force"]);
assert.equal(stageFromLog("[5/6] Model checks","force",2).step,5);
assert.equal(stageFromLog("[6/6] Creating launcher","force",5).total,6);
console.log("Force repair setup mode passed.");

import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import {createHash} from "node:crypto";
import {observe} from "../grace7-pilot.mjs";

function fixture(t) {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), "grace7-"));
  t.after(()=>fs.rmSync(base,{recursive:true,force:true}));
  const save = (name, value) => {
    const file = path.join(base,name);
    fs.mkdirSync(path.dirname(file), {recursive:true});
    fs.writeFileSync(file,JSON.stringify(value));
  };
  save("grace7-pilot/repeat/config.json",{enabled:true,from:"2026-12-21"});
  const basis = "a".repeat(64), sha = "b".repeat(40), tests_sha = "c".repeat(40);
  const nodeid = "tests/test_save.py::test_save[ru]";
  const state = {task:{task_id:123,basis_id:basis,product_source_sha:sha,autotests_sha:tests_sha},
    requirements:[{id:"REQ-1",actionable:true,oracle_id:"O"}],
    oracle_decisions:[{id:"O",requirement_id:"REQ-1",status:"CONFIRMED",expected_result:"Значение восстановлено"}],
    scenarios:[{id:"SCN-1",priority:"P1",requirement_ids:["REQ-1"],automation:{nodeid}}]};
  const write = ()=>save("slider-qa-task-state/123.json",state);
  write();
  const send = (action, extras={})=>observe(base,{task:"123",phase:"testing",run:"R",sha,tests_sha,
    action,execution_id:"one",...extras},new Date("2026-12-22"));
  const result = {returncode:0,finished:true,events:[{kind:"report",when:"call",outcome:"passed",
    test_id:createHash("sha256").update(nodeid).digest("hex")}]};
  return {send,state,write,result,basis,nodeid};
}

test("после паузы виден покрытый тест; поздний FAIL и новая стадия не наследуют PASS", t=>{
  const {send,result,nodeid}=fixture(t);
  assert.equal(send("before").prechecked,true);
  assert.equal(send("pytest",result).closed,1);
  send("checkpoint_stage");
  assert.equal(send("before",{selection:[nodeid],execution_id:"two"}).repeat_candidates,1);
  result.events[0].outcome="failed";
  assert.equal(send("pytest",{...result,execution_id:"two",returncode:1}).pending,1);
  assert.equal(send("complete_stage").records,2);
  assert.equal(send("sync",{phase:"stage-regression"}).records,0);
});

test("чужой параметр, смена basis во время прогона и чужой SHA не закрывают ожидание", t=>{
  const {send,result,state,write}=fixture(t);
  send("before");
  result.events[0].test_id="d".repeat(64);
  assert.equal(send("pytest",result).mapped,0);
  state.task.basis_id="e".repeat(64);
  write();
  assert.deepEqual(send("pytest",result).gaps,["UNBOUND_EXECUTION"]);
  assert.deepEqual(send("before",{sha:"f".repeat(40)}).gaps,["CANDIDATE_MISMATCH"]);
});

test("наблюдение reviewer требует точной связи, повтор ревизии не дублирует запись", t=>{
  const {send,state,write,basis}=fixture(t);
  delete state.scenarios[0].automation;
  write();
  const obs={scenario_id:"SCN-1",requirement_id:"REQ-1",author:"reviewer",basis_id:basis,kind:"runtime",status:"FAIL"};
  const receipt={ref:"revision:8",observations:[obs]};
  assert.equal(send("record_qa_output",receipt).pending,1);
  assert.equal(send("record_qa_output",receipt).records,1);
  obs.requirement_id="REQ-2";
  obs.status="PASS";
  assert.ok(send("record_qa_output",{...receipt,ref:"revision:9"}).gaps.includes("UNMAPPED_RECEIPT"));
  assert.equal(send("complete_stage").pending,1);
});

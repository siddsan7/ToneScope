import test from 'node:test';
import assert from 'node:assert/strict';
import {AdmissionGuard,admissionsDigest,promptDigest} from '../agent/lib/live-admission.ts';
import {HOLDOUT_PROTOCOL_SHA256,LIVE_PROTOCOL_SHA256,PROTOCOL_CEILINGS,consentDigest,livePolicySchema,type LivePolicy} from '../agent/lib/live-policy.ts';
import {livePolicy} from './live-fixture.ts';

const fixed='2026-12-02T00:00:00.000Z';
const rows=(scored:number,setup:number,lifecycle=0)=>[
 ...Array.from({length:scored},(_,i)=>({request_id:'scored_'+i,prompt_sha256:promptDigest('holdout '+i),role:'scored' as const})),
 ...Array.from({length:setup},(_,i)=>({request_id:'r_setup_'+i,prompt_sha256:promptDigest('keep level'),role:'setup' as const})),
 ...Array.from({length:lifecycle},(_,i)=>({request_id:'lifecycle_'+i,prompt_sha256:promptDigest('keep level'),role:'lifecycle' as const})),
];
const holdout=(admissions:ReturnType<typeof rows>):LivePolicy=>({...livePolicy(),protocol_sha256:HOLDOUT_PROTOCOL_SHA256,verified_model:'openai/gpt-6-luna-fast',provider_slug:'openai',max_requests:231,max_generations:1848,admissions_sha256:admissionsDigest(admissions)});
const request=(id:string,prompt:string)=>({schema_version:1 as const,request_id:id,session_id:'session_1',prompt});

test('v1 consent bytes and ceilings are unchanged',()=>{
 // Digest of the same fixed policy before the holdout protocol was added.
 assert.equal(consentDigest({...livePolicy(),verified_at:fixed}),'389f2a3e71982d5d7d077596130507aafb302ab5028250410aa9ae8b73205222');
 assert.deepEqual(PROTOCOL_CEILINGS[LIVE_PROTOCOL_SHA256],{max_requests:180,max_generations:1440,scored:168,setup:6,lifecycle:6});
 assert.throws(()=>livePolicySchema.parse({...livePolicy(),max_requests:181}),/protocol_request_ceiling/);
 assert.throws(()=>livePolicySchema.parse({...livePolicy(),max_generations:1441}),/protocol_request_ceiling/);
 assert.throws(()=>livePolicySchema.parse({...livePolicy(),protocol_sha256:'a'.repeat(64)}));
});

test('holdout policy admits 231 requests only on the openai route',()=>{
 const p=holdout(rows(225,6));
 assert.equal(livePolicySchema.parse(p).max_requests,231);
 assert.throws(()=>livePolicySchema.parse({...p,max_requests:232}));
 assert.throws(()=>livePolicySchema.parse({...p,max_generations:1849}));
 assert.throws(()=>livePolicySchema.parse({...p,provider_slug:'azure'}),/holdout_requires_openai_route/);
 assert.throws(()=>livePolicySchema.parse({...p,verified_model:'anthropic/claude-sonnet-5-5'}),/holdout_requires_openai_route/);
 assert.throws(()=>livePolicySchema.parse({...p,verified_model:'anthropic/claude-sonnet-5-5',provider_slug:'anthropic'}),/holdout_requires_openai_route/);
 // The v1 protocol keeps accepting other routes, as before.
 assert.equal(livePolicySchema.parse({...livePolicy(),verified_model:'openai/gpt-4.1-mini',provider_slug:'azure'}).provider_slug,'azure');
});

test('admission roles are capped by the consented protocol',()=>{
 const full=rows(225,6);
 const p=holdout(full);
 const guard=new AdmissionGuard(full,['scored','setup']);
 assert.equal(guard.validate(p,request('scored_224','holdout 224')),'scored');
 assert.equal(guard.validate(p,request('r_setup_5','keep level')),'setup');
 // The same 231-row schedule cannot be admitted under v1, whose ceiling is 168 scored requests.
 assert.throws(()=>guard.validate({...livePolicy(),admissions_sha256:admissionsDigest(full)},request('scored_0','holdout 0')),/admission_protocol_ceiling/);
 // The holdout protocol has no lifecycle slots.
 const lifecycle=rows(224,6,1);
 assert.throws(()=>new AdmissionGuard(lifecycle,['scored','setup']).validate(holdout(lifecycle),request('scored_0','holdout 0')),/admission_protocol_ceiling/);
 // A v1-sized schedule is still admitted under v1.
 const v1=rows(168,6,6);
 assert.equal(new AdmissionGuard(v1).validate({...livePolicy(),admissions_sha256:admissionsDigest(v1)},request('lifecycle_0','keep level')),'lifecycle');
 assert.throws(()=>new AdmissionGuard(rows(226,6)),/admission_role_ceiling/);
});

/**
 * Print the endpoint metadata digest and price ceilings that the live adapter will check for one model and provider.
 * Uses the adapter's own validator, so a consent built from this output matches what `verifyEndpointMetadata`
 * accepts. Reads the public, unauthenticated Gateway endpoint list; makes no model call.
 *
 * node --experimental-strip-types evals/holdout_endpoint.ts <creator/model> <provider_slug>
 */
import {endpointMetadata} from '../services/audio-assistant/agent/lib/gateway-metadata.ts';
import {jsonDigest} from '../services/audio-assistant/agent/lib/live-policy.ts';

const [model,provider]=process.argv.slice(2);
if(!model||!provider)throw Error('usage: holdout_endpoint.ts <creator/model> <provider_slug>');
const response=await fetch('https://ai-gateway.vercel.sh/v1/models/'+model.split('/').map(encodeURIComponent).join('/')+'/endpoints',{redirect:'error'});
if(!response.ok)throw Error('provider_metadata_unavailable');
const metadata=endpointMetadata(await response.json(),model,provider);
type Rates={[k:string]:unknown};
const p=metadata.endpoint.pricing as Rates;
const tiers=[p,...Object.values((p.service_tiers??{}) as Record<string,Rates>)];
const costs=(t:Rates,keys:string[])=>keys.flatMap(k=>{const v=t[k];return Array.isArray(v)?v.map(x=>(x as {cost:string}).cost):v===undefined?[]:[v as string];});
// Same rate set and arithmetic as verifyEndpointMetadata, so the ceilings equal its largest rate exactly.
const input=Math.max(...tiers.flatMap(t=>costs(t,['prompt','input_cache_read','input_cache_write','prompt_tiers','input_cache_read_tiers','input_cache_write_tiers'])).map(r=>Number(r)*1e6));
const output=Math.max(...tiers.flatMap(t=>costs(t,['completion','completion_tiers'])).map(r=>Number(r)*1e6));
process.stdout.write(JSON.stringify({verified_model:model,provider_slug:provider,metadata_sha256:jsonDigest(metadata),
 input_usd_per_million:input,output_usd_per_million:output,verified_at:new Date().toISOString()})+'\n');

// Bundle a parity shim (tools/ts_parity/shims/*.ts). Same module stubbing as
// ../build.mjs, with two differences so DB-bound services can actually run:
//  * the stub module's permissive proxy sits on the PROTOTYPE of
//    `module.exports`, so esbuild's `__toESM` interop (which creates the import
//    namespace from that prototype) keeps every named import callable
//    (`recordPostSessionPipeline(...)`, `getRepository(...)` → no-op proxy);
//  * a few names get real behaviour: `uuid.v4` (crypto), `Transactional()`
//    (identity method decorator), `typeorm.In` (a marker the fakes can read).
import * as esbuild from 'esbuild';
import path from 'path';
import { fileURLToPath } from 'url';
const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = process.env.VETTING_ENGINE_ROOT || path.resolve(HERE, '../../../../vetting_engine');
const [entry, out] = process.argv.slice(2);
const STUB = /^(typeorm|typeorm-.*|@anthropic-ai\/sdk|openai|axios|ioredis|bullmq|@google-cloud\/.*|mixpanel|pino.*|@sentry\/.*|express|jsonwebtoken|@turingenterprises\/.*|node-cron|dockerode|@kubernetes\/.*|prom-client|class-validator|joiful|joi|moment|moment-timezone|lodash.*|crypto-js|geoip-lite)$/;
const plugin = {
  name: 'stub',
  setup(b) {
    b.onResolve({ filter: /^uuid$/ }, (a) => ({ path: a.path, namespace: 'uuid' }));
    b.onLoad({ filter: /.*/, namespace: 'uuid' }, () => ({
      contents: "const c=require('crypto');exports.v4=()=>c.randomUUID();", loader: 'js',
    }));
    b.onResolve({ filter: STUB }, (a) => ({ path: a.path, namespace: 'stub' }));
    b.onResolve({ filter: /^server\// }, (a) => {
      // Pure utils the services compute with resolve to the real file.
      if (/^server\/services\/utils\/geoip$/.test(a.path))
        return { path: path.join(ROOT, a.path, 'index.ts'), namespace: 'file' };
      if (/server\/(services\/utils|metrics|middleware|clients|domain\/repositories|database|queues|core)/.test(a.path))
        return { path: a.path, namespace: 'stub' };
      return { path: path.join(ROOT, a.path) + '.ts', namespace: 'file' };
    });
    b.onLoad({ filter: /.*/, namespace: 'stub' }, () => ({
      contents:
        `const f=function(){return P};` +
        `const P=new Proxy(f,{get:(t,k)=>k===Symbol.toPrimitive?()=> '':(k==='then'?undefined:P),apply:()=>P,construct:()=>P});` +
        `const real={Transactional:()=>(t,k,d)=>d,In:(v)=>({__op:'in',value:v})};` +
        // record* metric helpers log to globalThis.__stubCalls so shims can assert on them.
        `const rec=(k)=>(...a)=>{(globalThis.__stubCalls=globalThis.__stubCalls||[]).push([k,...a]);};` +
        `const proto=new Proxy({},{get:(t,k)=>k==='__esModule'?true:(k in real?real[k]:(k==='then'?undefined:(typeof k==='string'&&/^record[A-Z]/.test(k)?rec(k):P)))});` +
        `module.exports=Object.create(proto);`,
      loader: 'js',
    }));
  },
};
await esbuild.build({
  entryPoints: [entry], bundle: true, platform: 'node', format: 'cjs', outfile: out,
  plugins: [plugin], logLevel: 'error', tsconfigRaw: { compilerOptions: { experimentalDecorators: true } },
  resolveExtensions: ['.ts', '.js', '.json'], nodePaths: [path.join(HERE, '..', 'node_modules')],
});

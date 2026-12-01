// Bundle a TS entry from the vetting_engine repo into a Node CJS file.
// Heavy/infra imports are replaced with permissive stubs so pure logic can run.
import * as esbuild from 'esbuild';
import path from "path";
import { fileURLToPath } from "url";
const ROOT = process.env.VETTING_ENGINE_ROOT || path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../../vetting_engine');
const [entry, out] = process.argv.slice(2);
const STUB = /^(typeorm|typeorm-.*|@anthropic-ai\/sdk|openai|axios|ioredis|bullmq|@google-cloud\/.*|mixpanel|uuid|pino.*|@sentry\/.*|express|jsonwebtoken|@turingenterprises\/.*|node-cron|dockerode|@kubernetes\/.*|prom-client|class-validator|joiful|joi|moment|moment-timezone|lodash.*|crypto-js|geoip-lite)$/;
const stubPlugin = {
  name: 'stub',
  setup(b) {
    b.onResolve({ filter: STUB }, a => ({ path: a.path, namespace: 'stub' }));
    b.onResolve({ filter: /^server\// }, a => {
      // infra modules → stub; everything else resolves into the repo
      if (/server\/(services\/utils|metrics|middleware|clients|domain\/repositories|database|queues|core)/.test(a.path))
        return { path: a.path, namespace: 'stub' };
      return { path: path.join(ROOT, a.path) + '.ts', namespace: 'file' };
    });
    b.onLoad({ filter: /.*/, namespace: 'stub' }, () => ({
      contents: `const h={get:(t,k)=>k==='__esModule'?true:(k in t?t[k]:P)};const f=function(){return P};const P=new Proxy(f,{get:(t,k)=>k===Symbol.toPrimitive?()=> '':(k==='then'?undefined:P),apply:()=>P,construct:()=>P});module.exports=new Proxy({},h);`,
      loader: 'js',
    }));
  },
};
await esbuild.build({
  entryPoints: [entry], bundle: true, platform: 'node', format: 'cjs', outfile: out,
  plugins: [stubPlugin], logLevel: 'error', tsconfigRaw: { compilerOptions: { experimentalDecorators: true } },
  resolveExtensions: ['.ts', '.js', '.json'], nodePaths: [path.join(path.dirname(fileURLToPath(import.meta.url)), 'node_modules')],
});

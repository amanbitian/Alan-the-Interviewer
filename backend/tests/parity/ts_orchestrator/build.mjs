// Bundle an entry that imports the ORIGINAL TS BrainOrchestrator (+ its real
// ResponseEvaluator / DynamicFollowup / planners) for the scenario parity test.
// Same stubbing rules as tools/ts_parity/build.mjs, plus directory `index.ts`
// resolution for `server/...` imports (the entity graph needs it).
import { createRequire } from 'module';
import fs from 'fs';
import path from 'path';
const [harness, root, entry, out] = process.argv.slice(2);
const require = createRequire(path.join(harness, 'package.json'));
const esbuild = require('esbuild');
const STUB = /^(typeorm|typeorm-.*|@anthropic-ai\/sdk|openai|axios|ioredis|bullmq|@google-cloud\/.*|mixpanel|uuid|pino.*|@sentry\/.*|express|jsonwebtoken|@turingenterprises\/.*|node-cron|dockerode|@kubernetes\/.*|prom-client|class-validator|joiful|joi|moment|moment-timezone|lodash.*|crypto-js|geoip-lite)$/;
const stubPlugin = {
  name: 'stub',
  setup(b) {
    // Stub path is made unique per importer so onLoad can export exactly the
    // names that importer asks for (esbuild's CJS interop only copies OWN keys,
    // so a bare Proxy module would hand every named import back as undefined).
    const stub = a => ({ path: a.path + '?from=' + a.importer, namespace: 'stub', pluginData: { spec: a.path, importer: a.importer } });
    b.onResolve({ filter: STUB }, stub);
    b.onResolve({ filter: /^server\// }, a => {
      if (/server\/(services\/utils|metrics|middleware|clients|domain\/repositories|database|queues|core)/.test(a.path))
        return stub(a);
      const base = path.join(root, a.path);
      if (fs.existsSync(base + '.ts')) return { path: base + '.ts', namespace: 'file' };
      if (fs.existsSync(path.join(base, 'index.ts'))) return { path: path.join(base, 'index.ts'), namespace: 'file' };
      return stub(a);
    });
    b.onLoad({ filter: /.*/, namespace: 'stub' }, a => {
      const { spec, importer } = a.pluginData || {};
      const names = new Set();
      let hasDefault = false;
      try {
        const src = fs.readFileSync(importer, 'utf8');
        const esc = spec.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
        const re = new RegExp(`import\\s+(type\\s+)?([^;]*?)\\s+from\\s+['"]${esc}['"]`, 'g');
        let m;
        while ((m = re.exec(src)) !== null) {
          if (m[1]) continue;
          const clause = m[2];
          const braces = clause.match(/\{([^}]*)\}/);
          if (braces) for (const part of braces[1].split(',')) {
            const name = part.trim().replace(/^type\s+/, '').split(/\s+as\s+/)[0].trim();
            if (name) names.add(name);
          }
          const ns = clause.match(/\*\s+as\s+(\w+)/);
          if (ns) {
            // Namespace members are often chained across lines (`jf\n  .array()`),
            // so export every `.member` name in the file — harmless over-inclusion.
            const use = /\.\s*([A-Za-z_$][\w$]*)/g;
            let u;
            while ((u = use.exec(src)) !== null) names.add(u[1]);
          }
          const head = clause.replace(/\{[^}]*\}/, '').replace(/\*\s+as\s+\w+/, '').replace(/,/g, '').trim();
          if (head) hasDefault = true;
        }
        const exp = new RegExp(`export\\s+\\{([^}]*)\\}\\s+from\\s+['"]${esc}['"]`, 'g');
        while ((m = exp.exec(src)) !== null) for (const part of m[1].split(',')) {
          const name = part.trim().split(/\s+as\s+/)[0].trim();
          if (name) names.add(name);
        }
      } catch (e) { /* fall back to the bare proxy */ }
      const P = `const f=function(){return P};const P=new Proxy(f,{get:(t,k)=>k===Symbol.toPrimitive?()=> '':(k==='then'?undefined:P),apply:()=>P,construct:()=>P});`;
      const lines = [P, 'const h={get:(t,k)=>k===\'__esModule\'?true:(k in t?t[k]:P)};', 'const o={};'];
      for (const n of names) lines.push(`o[${JSON.stringify(n)}]=P;`);
      lines.push(hasDefault ? 'o.default=P;' : '');
      lines.push('module.exports=new Proxy(o,h);');
      return { contents: lines.join('\n'), loader: 'js' };
    });
  },
};
await esbuild.build({
  entryPoints: [entry], bundle: true, platform: 'node', format: 'cjs', outfile: out,
  plugins: [stubPlugin], logLevel: 'error',
  tsconfigRaw: { compilerOptions: { experimentalDecorators: true } },
  resolveExtensions: ['.ts', '.js', '.json'], nodePaths: [path.join(harness, 'node_modules')],
});

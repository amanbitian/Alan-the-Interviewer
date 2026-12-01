// Imported first by postSessionReportShim.ts: gives the stubbed `uuid` module a
// real `v4` before the services' `import { v4 as uuidv4 } from 'uuid'` binds it
// (the permissive stub proxy has no own keys, so the named import would be
// undefined). Ids are ignored by the parity comparison.
// eslint-disable-next-line @typescript-eslint/no-var-requires
const uuidStub: any = require('uuid');
let n = 0;
uuidStub.v4 = () => `uuid-${++n}`;
export {};

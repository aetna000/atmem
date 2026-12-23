# `@atmem/client`

A typed client for AtMem's `/v1` API, for Node 20 and later. It returns AtMem's own
results and errors, and stops a request that takes too long.

```ts
import {AtMemClient} from "@atmem/client";
const atmem = new AtMemClient({endpoint: "http://127.0.0.1:8765", token: process.env.ATMEM_TOKEN!});
await atmem.remember("Synthetic preference", "example-1");
console.log(await atmem.query("preference"));
```

// Real operations against a disposable MongoDB that holds MongoDB's public sample data.
// The faults are ordinary mistakes; the plans, counters, logs and metrics files they leave are the server's own.
//   node workload.mjs setup | load | contend | fix | unfix | truth     (DRIVER_ROOT = a folder whose node_modules holds the mongodb driver)
import { createRequire } from "node:module";
const { MongoClient } = createRequire(process.env.DRIVER_ROOT + "/")("mongodb");
const uri = process.env.LAB_URI ?? "mongodb://127.0.0.1:27099/?directConnection=true";
if (!/^mongodb:\/\/(127\.0\.0\.1|localhost)[:/]/.test(uri)) throw new Error("The workload runs on a local lab server only");
const client = await new MongoClient(uri, { appName: "sample-app", maxPoolSize: 60 }).connect();
const seconds = Number(process.env.LAB_SECONDS ?? 20);
const c = (db, name) => client.db(db).collection(name);
const comments = c("sample_mflix", "comments"), movies = c("sample_mflix", "movies");
const planets = c("sample_guides", "planets"), listings = c("sample_airbnb", "listingsAndReviews");
const until = Date.now() + seconds * 1000;
const loop = async (n, work) => {
  let done = 0;
  await Promise.all(Array.from({ length: n }, async () => { while (Date.now() < until) { await work(done++); } }));
  return done;
};
const topRated = year => movies.find({ year }).sort({ "imdb.rating": -1 }).limit(5).toArray();

const steps = {
  async setup() {
    await movies.createIndex({ year: 1 });
    await movies.createIndex({ year: 1, "imdb.rating": -1 });
    await c("sample_mflix", "users").createIndex({ email: 1 }, { unique: true });
    await c("sample_mflix", "sessions").createIndex({ user_id: 1 }, { unique: true });
    await c("sample_training", "grades").createIndex({ class_id: 1 });
    await c("sample_mflix", "sessions").createIndex({ jwt: 1 }, { expireAfterSeconds: 31536000 });
  },
  async load() {
    const emails = await comments.distinct("email");
    const counts = await Promise.all([
      loop(2, n => comments.find({ email: emails[n % emails.length] }).sort({ date: -1 }).limit(10).toArray()),
      loop(1, async () => { for (let i = 0; i < 20; i++) await planets.find({ hasRings: true }).toArray(); await new Promise(r => setTimeout(r, 20)); }),
      loop(1, async n => { await topRated(1980 + n % 35); await new Promise(r => setTimeout(r, 5)); }),
      loop(1, async () => { await listings.findOne({ _id: "10006546" }, { projection: { name: 1 } }); await new Promise(r => setTimeout(r, 25)); }),
    ]);
    console.log({ costly: counts[0], harmlessScanRounds: counts[1], indexed: counts[2], byId: counts[3] });
  },
  // What a person does after reading the report: add the index. Then the same queries as before.
  async fix() {
    await comments.createIndex({ email: 1, date: -1 }, { name: "bench_email_date" });
    const emails = await comments.distinct("email");
    for (let n = 0; n < 200; n++) await comments.find({ email: emails[n % emails.length] }).sort({ date: -1 }).limit(10).toArray();
  },
  async unfix() {
    await comments.dropIndex("bench_email_date");
  },
  // The server's own plain copy of its newest flight-recorder sample, to check the decoder against.
  async truth() {
    const { data } = await client.db("admin").command({ getDiagnosticData: 1 });
    const { serverStatus: s } = data;
    console.log(JSON.stringify({ at: data.start, uptime: Number(s.uptimeMillis), query: Number(s.opcounters.query), command: Number(s.opcounters.command),
      cache: Number(s.wiredTiger.cache["bytes currently in the cache"]), scanned: Number(s.metrics.queryExecutor.scannedObjects) }));
  },
  // A queue for read tickets: a fast, well-indexed query spends its time waiting behind heavy scans.
  async contend() {
    const admin = client.db("admin");
    const was = await admin.command({ getParameter: 1, storageEngineConcurrentReadTransactions: 1, storageEngineConcurrencyAdjustmentAlgorithm: 1 });
    await admin.command({ setParameter: 1, storageEngineConcurrencyAdjustmentAlgorithm: "fixedConcurrentTransactions" });
    await admin.command({ setParameter: 1, storageEngineConcurrentReadTransactions: 5 });
    try {
      const [heavy, victims] = await Promise.all([
        loop(24, () => listings.countDocuments({ "reviews.comments": /zzzz/ })),
        loop(2, n => movies.find({ year: 1980 + n % 35, type: "movie" }).sort({ "imdb.rating": -1 }).limit(5).toArray()),
      ]);
      console.log({ heavy, victims });
    } finally {
      await admin.command({ setParameter: 1, storageEngineConcurrentReadTransactions: was.storageEngineConcurrentReadTransactions });
      await admin.command({ setParameter: 1, storageEngineConcurrencyAdjustmentAlgorithm: was.storageEngineConcurrencyAdjustmentAlgorithm });
    }
  },
};
try { await steps[process.argv[2]](); } finally { await client.close(); }

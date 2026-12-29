<script lang="ts">
  import { act, errMsg } from "$lib/act";
  import type { FlightStatusPause } from "$lib/api-types";
  import { Badge } from "$lib/components/ui/badge";
  import { Button } from "$lib/components/ui/button";
  import { Input } from "$lib/components/ui/input";
  import { apiCall } from "$lib/contract";
  import { loadFlightStatus } from "$lib/flightstatus.svelte";
  import { toast } from "svelte-sonner";
  import { onMount } from "svelte";

  type Source = "flightaware" | "aerodatabox";
  type Loaded = { has_key: boolean; key_from_environment: boolean; has_alerts_key?: boolean; alerts_key_from_environment?: boolean; limit: number; used: number; month: string; paused: FlightStatusPause | null };
  type Body = { key?: string; alerts_key?: string; limit?: number };

  const COPY = {
    flightaware: {
      name: "FlightAware", keyName: "AeroAPI key", paste: "Paste your AeroAPI key",
      intro: "Gates, terminals and baggage claim for flights about two days out or less, from FlightAware’s AeroAPI.",
      sent: "Once a key is saved, Waypoint asks FlightAware (aeroapi.flightaware.com) about each flight that is within about two days: only its flight number and a time window around its departure go, never a name or a confirmation code. If FlightAware has no such flight, or fails, Waypoint asks AeroDataBox when that is set up. AeroAPI charges per request, with a monthly free allowance, and its personal-use terms apply: check FlightAware’s current price and terms. Waypoint stops asking for the rest of the month once the monthly limit below is used.",
    },
    aerodatabox: {
      name: "AeroDataBox", keyName: "RapidAPI key", paste: "Paste your RapidAPI key",
      intro: "Live status for every flight, and for flights further out than FlightAware answers, from AeroDataBox through RapidAPI.",
      sent: "Once a key is saved, Waypoint asks AeroDataBox (through RapidAPI) about each flight it is watching: only its flight number and its local departure date go, never a name or a confirmation code. Subscribe to AeroDataBox on RapidAPI first; the free plan allows 400 calls a month. Waypoint stops asking for the rest of the month once the monthly limit below is used.",
    },
  } as const;
  const ON_SERVER = "This key comes from the server’s environment. Change or remove it there, then restart Waypoint.";

  let { source }: { source: Source } = $props();
  const copy = $derived(COPY[source]);
  const path = $derived(`/api/${source}-settings` as const);

  let saved = $state<Loaded | null>(null);
  let problem = $state("");
  let key = $state("");
  let alertsKey = $state("");
  let limit = $state<string | number>("");
  let formError = $state("");
  let saving = $state(false);

  const keyState = (has: boolean | undefined, supplied: boolean | undefined) => (supplied ? "Set on the server" : has ? "Set" : "Not set");
  const takesAKey = $derived(!saved?.key_from_environment || (source === "aerodatabox" && !saved.alerts_key_from_environment));

  const adopt = (s: Loaded) => { saved = s; key = ""; alertsKey = ""; limit = String(s.limit); };
  const get = (): Promise<Loaded> => (source === "flightaware"
    ? apiCall<"GET /api/flightaware-settings">("/api/flightaware-settings")
    : apiCall<"GET /api/aerodatabox-settings">("/api/aerodatabox-settings"));
  const post = (body: Body): Promise<Loaded> => (source === "flightaware"
    ? apiCall<"POST /api/flightaware-settings">("/api/flightaware-settings", { method: "POST", body })
    : apiCall<"POST /api/aerodatabox-settings">("/api/aerodatabox-settings", { method: "POST", body }));

  async function load() {
    try { adopt(await get()); problem = ""; }
    catch (err) { problem = errMsg(err); }
  }
  onMount(load);

  async function send(body: Body, done: string) {
    formError = "";
    await act(async () => {
      adopt(await post(body));
      toast.success(done);
      void loadFlightStatus();
    }, { busy: (on) => (saving = on), onError: (m) => (formError = m) });
  }

  const at = (t: string) => new Intl.DateTimeFormat(undefined, { hour: "numeric", minute: "2-digit" }).format(new Date(t));
  function pausedText(p: FlightStatusPause): string {
    if (p.reason === "limit") return `Monthly limit reached: ${copy.name} isn’t asked again until ${new Date(p.until).toLocaleDateString(undefined, { month: "short", day: "numeric" })}.`;
    if (p.reason === "key") return `${copy.name} didn’t accept this key, so it isn’t asked until ${at(p.until)}. ${saved?.key_from_environment ? "Correct it on the server, then restart Waypoint to try now." : "Check the key, then save it again to try now."}`;
    return `${copy.name} says Waypoint has made too many requests, so it isn’t asked until ${at(p.until)}.`;
  }

  function save(e: SubmitEvent) {
    e.preventDefault();
    const body: Body = {};
    if (key.trim()) body.key = key.trim();
    if (alertsKey.trim()) body.alerts_key = alertsKey.trim();
    if (String(limit).trim() !== String(saved?.limit)) body.limit = Number(limit);
    if (!Object.keys(body).length) { formError = takesAKey ? "Enter a key or change the monthly limit first." : "Change the monthly limit first."; return; }
    return send(body, `${copy.name} settings saved`);
  }
</script>

<div class="space-y-2">
  <h3 id="{source}-title" class="px-1 text-base font-medium">{copy.name}</h3>
  <p class="px-1 text-sm text-muted-foreground">{copy.intro}</p>
  <details class="px-1 text-sm text-muted-foreground"><summary class="cursor-pointer py-1">What is sent, and what it costs</summary><p class="mt-2">{copy.sent}</p></details>
  <div class="rows" data-path={path}>
    {#if problem}
      <div class="row"><p class="text-sm text-signal-ink" role="status">{problem}</p><Button variant="outline" onclick={load}>Try again</Button></div>
    {:else if !saved}
      <div class="row"><p class="text-sm text-muted-foreground">Loading…</p></div>
    {:else}
      <form class="row flex-col items-stretch gap-4" onsubmit={save} aria-labelledby="{source}-title">
        <div class="flex items-center justify-between gap-3 text-sm">
          <span class="font-medium">{copy.keyName}</span>
          <Badge variant="outline" data-testid="{source}-key-state">{keyState(saved.has_key, saved.key_from_environment)}</Badge>
        </div>
        {#if saved.key_from_environment}
          <p class="text-sm text-muted-foreground">{ON_SERVER}</p>
        {:else}
          <label class="flex flex-col gap-1.5 text-sm"><span class="font-medium">{saved.has_key ? "Replace the key" : "Key"}</span>
            <Input bind:value={key} type="password" maxlength={200} autocomplete="off" spellcheck={false} placeholder={saved.has_key ? "Paste a new key" : copy.paste} />
            <span class="text-muted-foreground">Kept on the server, encrypted, and never shown again. Remove it to turn this source off.</span></label>
        {/if}
        {#if source === "aerodatabox"}
          <div class="flex items-center justify-between gap-3 text-sm">
            <span class="font-medium">API.Market key for alerts</span>
            <Badge variant="outline" data-testid="aerodatabox-alerts-state">{keyState(saved.has_alerts_key, saved.alerts_key_from_environment)}</Badge>
          </div>
          {#if saved.alerts_key_from_environment}
            <p class="text-sm text-muted-foreground">Turns on pushes for gate, delay and baggage changes. They also need a public https address for Waypoint. {ON_SERVER}</p>
          {:else}
            <label class="flex flex-col gap-1.5 text-sm"><span class="font-medium">{saved.has_alerts_key ? "Replace the alerts key" : "Alerts key"}</span>
              <Input bind:value={alertsKey} type="password" maxlength={200} autocomplete="off" spellcheck={false} placeholder={saved.has_alerts_key ? "Paste a new alerts key" : "Optional: paste your API.Market key"} />
              <span class="text-muted-foreground">Optional. Turns on pushes for gate, delay and baggage changes. They also need a public https address for Waypoint.</span></label>
          {/if}
        {/if}
        <label class="flex flex-col gap-1.5 text-sm"><span class="font-medium">Monthly limit</span>
          <Input bind:value={limit} type="number" inputmode="numeric" min={1} max={100000} autocomplete="off" />
          <span class="text-muted-foreground">Requests Waypoint may make this month before it pauses until the next.</span></label>
        <p class="text-sm" data-testid="{source}-usage">{saved.used} of {saved.limit} requests used this month</p>
        {#if saved.paused}<p class="rounded-lg bg-signal-soft p-3 text-sm text-signal-ink" role="status" data-testid="{source}-paused">{pausedText(saved.paused)}</p>{/if}
        {#if formError}<p class="rounded-lg bg-signal-soft p-3 text-sm text-signal-ink" role="alert">{formError}</p>{/if}
        <div class="flex flex-wrap gap-2">
          <Button type="submit" disabled={saving}>{saving ? "Saving…" : "Save"}</Button>
          {#if saved.has_key && !saved.key_from_environment}<Button type="button" variant="outline" disabled={saving} onclick={() => send({ key: "" }, `${copy.name} key removed`)}>Remove key</Button>{/if}
          {#if saved.has_alerts_key && !saved.alerts_key_from_environment}<Button type="button" variant="outline" disabled={saving} onclick={() => send({ alerts_key: "" }, "Alerts key removed")}>Remove alerts key</Button>{/if}
        </div>
      </form>
    {/if}
  </div>
</div>

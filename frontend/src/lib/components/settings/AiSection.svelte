<script lang="ts">
  import { errMsg } from "$lib/act";
  import type { AiSettings } from "$lib/api-types";
  import ServerSettingsOff from "$lib/components/settings/ServerSettingsOff.svelte";
  import { Button } from "$lib/components/ui/button";
  import { apiCall } from "$lib/contract";
  import { onMount } from "svelte";

  let current = $state<AiSettings | null>(null);
  let problem = $state("");

  async function load() {
    try { current = await apiCall<"GET /api/ai">("/api/ai"); problem = ""; }
    catch (err) { problem = errMsg(err); }
  }
  onMount(load);
</script>

<section aria-labelledby="ai-title" class="space-y-2">
  <h2 id="ai-title" class="eyebrow px-1">AI</h2>
  <p class="px-1 text-sm text-muted-foreground">Use AI to fill in what Waypoint couldn’t read in booking emails, and to suggest a trip’s destination.</p>
  <details class="px-1 text-sm text-muted-foreground"><summary class="cursor-pointer py-1">How email is shared</summary><p class="mt-2">Applies to all household mailboxes. AI is used exactly when an Ollama address and a model are set on Waypoint’s server; with either missing, no email text is sent. While both are set, Waypoint sends the text of booking emails it couldn’t read fully to that Ollama server to fill the gaps, including ones already waiting in Review, a few times at most. It goes to your own server and nowhere else. Complete bookings are added automatically; missing details stay in Review.</p></details>
  <div class="rows">
    {#if problem}
      <div class="row"><p class="text-sm text-signal-ink" role="status">{problem}</p><Button variant="outline" onclick={load}>Try again</Button></div>
    {:else if !current}
      <div class="row"><p class="text-sm text-muted-foreground">Loading…</p></div>
    {:else}
      <div class="row">
        {#if current.model}<p class="text-sm break-words text-muted-foreground" role="status">AI is on, with the model <code class="text-foreground">{current.model}</code>.</p>
        {:else}<ServerSettingsOff off="AI is off" turn="it" missing={current.missing} invalid={current.invalid} />{/if}
      </div>
    {/if}
  </div>
</section>

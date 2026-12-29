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
  <div class="rows">
    {#if problem}
      <div class="row"><p class="text-sm text-signal-ink" role="status">{problem}</p><Button variant="outline" onclick={load}>Try again</Button></div>
    {:else if !current}
      <div class="row"><p class="text-sm text-muted-foreground">Loading…</p></div>
    {:else}
      <div class="row">
        {#if current.model}<p class="text-sm break-words text-muted-foreground" role="status">On, using <code class="text-foreground">{current.model}</code>.</p>
        {:else}<ServerSettingsOff missing={current.missing} invalid={current.invalid} />{/if}
      </div>
    {/if}
  </div>
</section>

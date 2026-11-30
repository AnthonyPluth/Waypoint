<script lang="ts">
  let { progress, label = "", class: cls = "" }: { progress: number; label?: string; class?: string } = $props();

  const along = $derived(Number.isNaN(progress) ? 0 : Math.min(1, Math.max(0, progress)));
  const percent = $derived(`${Math.round(along * 1000) / 10}%`);
</script>

<span class={`relative flex h-4 items-center ${cls}`} role={label ? "img" : undefined} aria-label={label || undefined} aria-hidden={label ? undefined : "true"} data-tracker data-progress={along}>
  <span class="h-0.5 w-full rounded-full bg-border"></span>
  <span class="absolute left-0 h-0.5 rounded-full bg-primary" style={`width: ${percent}`}></span>
  <i class="absolute size-2.5 -translate-x-1/2 rounded-full bg-primary" style={`left: ${percent}`} data-plane></i>
</span>

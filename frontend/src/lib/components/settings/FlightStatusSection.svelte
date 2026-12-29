<script lang="ts">
  import FlightSourceForm from "./FlightSourceForm.svelte";
</script>

<section aria-labelledby="flightstatus-title" class="space-y-6">
  <div class="space-y-2">
    <h2 id="flightstatus-title" class="eyebrow px-1">Flight status</h2>
    <p class="px-1 text-sm text-muted-foreground">Live delays, gates and baggage claim. Waypoint asks FlightAware first for a flight leaving within about two days, and AeroDataBox for any other. Set a key for either, or both, on the server.</p>
  </div>
  <FlightSourceForm source="flightaware" />
  <FlightSourceForm source="aerodatabox" />
</section>

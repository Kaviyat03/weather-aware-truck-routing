import { useState } from "react";
import {
  Box,
  Button,
  CircularProgress,
  FormHelperText,
  IconButton,
  InputAdornment,
  Popover,
  Stack,
  TextField,
  ToggleButton,
  ToggleButtonGroup,
  Typography,
} from "@mui/material";
import { formatUtc } from "../tripPresentation";
import { departureInputId, sampleDeparture, swapTripLocations } from "../tripDraft";
import DashboardIcon from "./DashboardIcon";

const INTERVALS = [10, 25, 50];
const browserTimeZone = Intl.DateTimeFormat().resolvedOptions().timeZone;

function lastForecastDeparture(now) {
  return new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate() + 16) - 3600000);
}
function fieldIcon(name) {
  return <InputAdornment position="start"><DashboardIcon name={name} fontSize="small" color="action" /></InputAdornment>;
}

function validateTrip(values) {
  const errors = {};
  const origin = values.origin.trim();
  const destination = values.destination.trim();

  if (!origin) {
    errors.origin = "Enter an origin.";
  }

  if (!destination) {
    errors.destination = "Enter a destination.";
  }

  if (origin && destination && origin.toLowerCase() === destination.toLowerCase()) {
    errors.destination = "Origin and destination must be different.";
  }

  if (!values.departureTime) {
    errors.departureTime = "Enter a departure date and time.";
  } else {
    const departure = new Date(values.departureTime);
    if (Number.isNaN(departure.getTime())) {
      errors.departureTime = "Enter a valid departure date and time.";
    } else if (localDateTimeValue(departure) !== values.departureTime.slice(0, 16)) {
      errors.departureTime = "That time does not exist in your browser time zone. Choose another time.";
    } else if (departure.getTime() <= Date.now()) {
      errors.departureTime = "Departure time must be in the future.";
    } else if (departure > lastForecastDeparture(new Date())) {
      errors.departureTime = "Choose a departure within the weather forecast window.";
    }
  }

  const loadWeight = Number(values.loadWeight);
  if (!Number.isFinite(loadWeight) || loadWeight <= 0) {
    errors.loadWeight = "Enter a load weight greater than 0 lb.";
  }

  const interval = Number(values.interval);
  if (!INTERVALS.includes(interval)) {
    errors.interval = "Choose a checkpoint interval of 10, 25, or 50 miles.";
  }

  return errors;
}

function buildPayload(values) {
  return {
    origin: values.origin.trim(),
    destination: values.destination.trim(),
    departureTime: new Date(values.departureTime).toISOString(),
    loadWeight: Number(values.loadWeight),
    interval: Number(values.interval),
  };
}

function localDateTimeValue(date) {
  const pad = (value) => String(value).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

function TripForm({ values, onSubmit, onChange, loading, serverErrors }) {
  const [errors, setErrors] = useState({});
  const [hasSubmitted, setHasSubmitted] = useState(false);
  const [loadHelp, setLoadHelp] = useState(null);
  const [departureBounds] = useState(() => {
    const now = new Date();
    return { min: localDateTimeValue(now), max: localDateTimeValue(lastForecastDeparture(now)) };
  });
  const draftDeparture = new Date(values.departureTime);
  const fieldError = (name) => errors[name] || serverErrors?.[name]?.[0];

  function useSampleTrip() {
    onChange({
      origin: "Dallas, TX, USA", destination: "Atlanta, GA, USA", loadWeight: "45000",
      departureTime: localDateTimeValue(sampleDeparture()), interval: 25,
    });
    setErrors({});
  }

  function updateValues(nextValues) {
    onChange(nextValues);
    if (hasSubmitted) {
      setErrors(validateTrip(nextValues));
    }
  }

  function handleChange({ target: { name, value } }) {
    updateValues({ ...values, [name]: value });
  }

  function handleSubmit(event) {
    event.preventDefault();
    if (loading) return;

    const nextErrors = validateTrip(values);

    setHasSubmitted(true);
    setErrors(nextErrors);
    if (Object.keys(nextErrors).length > 0) {
      return;
    }

    onSubmit(buildPayload(values));
  }

  return (
    <Box
      component="form"
      onSubmit={handleSubmit}
      noValidate
      aria-busy={loading}
      sx={{ display: "grid", gap: 2 }}
    >
      <Stack direction="row" sx={{ alignItems: "center", justifyContent: "space-between" }}>
        <Button type="button" size="small" aria-label="Use sample trip" onClick={useSampleTrip} disabled={loading}
          sx={{ px: 1, minHeight: 36, color: "primary.dark", textDecoration: "underline", textUnderlineOffset: "3px" }}>
          Use sample trip
        </Button>
        <IconButton size="small" type="button" aria-label="Swap origin and destination" title="Swap origin and destination"
          disabled={loading || !(values.origin || values.destination)}
          onClick={() => updateValues(swapTripLocations(values))}
          sx={{ width: 36, height: 36, border: 1, borderColor: "divider", borderRadius: 2 }}>
          <DashboardIcon name="swap" fontSize="small" />
        </IconButton>
      </Stack>
      <Box
        sx={{
          display: "grid",
          gap: 1.75,
          gridTemplateColumns: { xs: "1fr", sm: "repeat(2, minmax(0, 1fr))", md: "1fr" },
        }}
      >
        <TextField
          label="Origin"
          name="origin"
          value={values.origin}
          onChange={handleChange}
          error={Boolean(fieldError("origin"))}
          helperText={fieldError("origin") || "City, address, or place name"}
          slotProps={{ htmlInput: { maxLength: 200 }, input: { startAdornment: fieldIcon("origin") } }}
          disabled={loading}
          fullWidth
          required
        />
        <TextField
          label="Destination"
          name="destination"
          value={values.destination}
          onChange={handleChange}
          error={Boolean(fieldError("destination"))}
          helperText={fieldError("destination") || "City, address, or place name"}
          slotProps={{ htmlInput: { maxLength: 200 }, input: { startAdornment: fieldIcon("destination") } }}
          disabled={loading}
          fullWidth
          required
        />
        <TextField
          id={departureInputId}
          label="Departure date and time"
          name="departureTime"
          type="datetime-local"
          value={values.departureTime}
          onChange={handleChange}
          error={Boolean(fieldError("departureTime"))}
          helperText={
            fieldError("departureTime") ||
            (Number.isFinite(draftDeparture.getTime())
              ? `${browserTimeZone} · ${formatUtc(draftDeparture)}`
              : `Browser time zone (${browserTimeZone}).`)
          }
          slotProps={{
            inputLabel: { shrink: true },
            htmlInput: departureBounds,
            input: { startAdornment: fieldIcon("calendar") },
          }}
          disabled={loading}
          fullWidth
          required
          sx={{ gridColumn: { sm: "1 / -1" } }}
        />
        <TextField
          label="Truck load weight (lb)"
          name="loadWeight"
          type="number"
          value={values.loadWeight}
          onChange={handleChange}
          error={Boolean(fieldError("loadWeight"))}
          helperText={fieldError("loadWeight")}
          slotProps={{
            htmlInput: { min: 0, step: "any" },
            input: {
              startAdornment: fieldIcon("weight"),
              endAdornment: (
                <InputAdornment position="end">
                  <IconButton size="small" edge="end" type="button" aria-label="Truck load risk rules"
                    aria-expanded={Boolean(loadHelp)} aria-controls={loadHelp ? "load-risk-rules" : undefined}
                    onClick={(event) => setLoadHelp(event.currentTarget)}>
                    <DashboardIcon name="info" fontSize="small" />
                  </IconButton>
                </InputAdornment>
              ),
            },
          }}
          disabled={loading}
          fullWidth
          required
        />
        <Box>
          <Typography id="checkpoint-interval-label" variant="body2" fontWeight={700} sx={{ mb: 0.75 }}>
            Checkpoint spacing
          </Typography>
          <ToggleButtonGroup exclusive fullWidth size="small" disabled={loading}
            value={values.interval}
            onChange={(_, interval) => { if (interval !== null) updateValues({ ...values, interval }); }}
            aria-labelledby="checkpoint-interval-label"
            aria-describedby="checkpoint-interval-help"
            sx={{ "& .MuiToggleButton-root": { textTransform: "none", fontWeight: 700, minHeight: 40 },
              "& .Mui-selected": { color: "primary.dark", bgcolor: "#EFF6FF" } }}
          >
            {INTERVALS.map((miles) => (
              <ToggleButton key={miles} value={miles}>{miles} mi</ToggleButton>
            ))}
          </ToggleButtonGroup>
          <FormHelperText id="checkpoint-interval-help" error={Boolean(fieldError("interval"))}>
            {fieldError("interval") || "Distance between weather checkpoints"}
          </FormHelperText>
        </Box>
      </Box>
      <Popover open={Boolean(loadHelp)} anchorEl={loadHelp} onClose={() => setLoadHelp(null)}
        anchorOrigin={{ vertical: "bottom", horizontal: "right" }}
        transformOrigin={{ vertical: "top", horizontal: "right" }}
        slotProps={{ paper: { id: "load-risk-rules", role: "dialog", "aria-labelledby": "load-risk-title", sx: { p: 2, maxWidth: "min(21rem, calc(100vw - 2rem))" } } }}>
        <Typography id="load-risk-title" fontWeight={700} variant="body2">How wind affects loaded trucks</Typography>
        <Box component="ul" sx={{ pl: 2.5, mb: 0, mt: 1 }}>
          <Typography component="li" variant="body2">55 mph or more means No Travel at any weight.</Typography>
          <Typography component="li" variant="body2">45 to below 55 mph means No Travel above 30,000 lb.</Typography>
          <Typography component="li" variant="body2">35 to below 45 mph means Severe above 40,000 lb.</Typography>
        </Box>
      </Popover>
      <Button
        type="submit"
        variant="contained"
        size="large"
        disabled={loading}
        fullWidth
        startIcon={loading ? <CircularProgress size={16} color="inherit" /> : <DashboardIcon name="route" />}
        sx={{ minHeight: 46 }}
      >
        {loading ? "Finding routes and checking weather…" : "Find Routes"}
      </Button>
    </Box>
  );
}

export default TripForm;

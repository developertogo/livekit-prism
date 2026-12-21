package main

import (
	"bytes"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestHandleToolExecution_QueryFunnel(t *testing.T) {
	// Initialize router without LiveKit and ClickHouse (offline test mode)
	telemetry := NewTelemetryRecorder("", 100)
	defer telemetry.Close()
	router := NewDualChannelRouter(nil, telemetry, "", "", "")

	reqPayload := ToolExecutionRequest{
		RoomName:  "test-room",
		SessionID: "test-session-123",
		Tool:      "query_funnel",
		Args: map[string]interface{}{
			"funnel_id": "checkout_v2",
		},
	}
	body, _ := json.Marshal(reqPayload)

	req := httptest.NewRequest(http.MethodPost, "/api/tools/funnel", bytes.NewReader(body))
	req.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()

	router.HandleToolExecution(w, req)

	res := w.Result()
	if res.StatusCode != http.StatusOK {
		t.Fatalf("expected status 200 OK, got %d", res.StatusCode)
	}

	var resp ToolExecutionResponse
	if err := json.NewDecoder(res.Body).Decode(&resp); err != nil {
		t.Fatalf("failed to decode response: %v", err)
	}

	// Verify Contract B: Speech-ready delta
	if !strings.Contains(resp.SpeechReadyDelta, "checkout funnel") {
		t.Errorf("expected speech delta to mention checkout funnel, got: %s", resp.SpeechReadyDelta)
	}
	words := strings.Fields(resp.SpeechReadyDelta)
	if len(words) > 35 {
		t.Errorf("expected speech delta under 35 words (< 30 tokens), got %d words: %s", len(words), resp.SpeechReadyDelta)
	}

	if resp.CardBytes <= 0 {
		t.Errorf("expected non-zero card bytes, got %d", resp.CardBytes)
	}

	if lat := res.Header.Get("X-Gateway-Duration-Ms"); lat == "" {
		t.Errorf("expected X-Gateway-Duration-Ms header to be set")
	}
}

func TestHandleToolExecution_QueryErrors(t *testing.T) {
	router := NewDualChannelRouter(nil, nil, "", "", "")

	reqPayload := ToolExecutionRequest{
		RoomName:  "test-room",
		SessionID: "test-session-errors",
		Tool:      "query_errors",
		Args: map[string]interface{}{
			"timeframe": "24h",
		},
	}
	body, _ := json.Marshal(reqPayload)

	req := httptest.NewRequest(http.MethodPost, "/api/tools/execute", bytes.NewReader(body))
	w := httptest.NewRecorder()
	router.HandleToolExecution(w, req)

	res := w.Result()
	if res.StatusCode != http.StatusOK {
		t.Fatalf("expected status 200 OK, got %d", res.StatusCode)
	}

	var resp ToolExecutionResponse
	if err := json.NewDecoder(res.Body).Decode(&resp); err != nil {
		t.Fatalf("failed to decode response: %v", err)
	}

	if !strings.Contains(resp.SpeechReadyDelta, "server errors") {
		t.Errorf("expected speech delta to mention server errors, got: %s", resp.SpeechReadyDelta)
	}
	if resp.CardBytes <= 0 {
		t.Errorf("expected visual card payload to be generated")
	}
}

func TestHandleToolExecution_QueryRetention(t *testing.T) {
	router := NewDualChannelRouter(nil, nil, "", "", "")

	reqPayload := ToolExecutionRequest{
		RoomName:  "test-room",
		SessionID: "test-session-retention",
		Tool:      "query_retention",
		Args: map[string]interface{}{
			"cohort_id": "weekly_active",
		},
	}
	body, _ := json.Marshal(reqPayload)

	req := httptest.NewRequest(http.MethodPost, "/api/tools/execute", bytes.NewReader(body))
	w := httptest.NewRecorder()
	router.HandleToolExecution(w, req)

	res := w.Result()
	if res.StatusCode != http.StatusOK {
		t.Fatalf("expected status 200 OK, got %d", res.StatusCode)
	}

	var resp ToolExecutionResponse
	if err := json.NewDecoder(res.Body).Decode(&resp); err != nil {
		t.Fatalf("failed to decode response: %v", err)
	}

	if !strings.Contains(resp.SpeechReadyDelta, "retention") {
		t.Errorf("expected speech delta to mention retention, got: %s", resp.SpeechReadyDelta)
	}
}

func TestHandleToolExecution_QueryHogQL(t *testing.T) {
	router := NewDualChannelRouter(nil, nil, "", "", "")

	reqPayload := ToolExecutionRequest{
		RoomName:  "test-room",
		SessionID: "test-session-hogql",
		Tool:      "query_hogql",
		Args: map[string]interface{}{
			"query": "SELECT count() FROM events",
		},
	}
	body, _ := json.Marshal(reqPayload)

	req := httptest.NewRequest(http.MethodPost, "/api/tools/hogql", bytes.NewReader(body))
	w := httptest.NewRecorder()
	router.HandleHogQL(w, req)

	res := w.Result()
	if res.StatusCode != http.StatusOK {
		t.Fatalf("expected status 200 OK, got %d", res.StatusCode)
	}

	var resp ToolExecutionResponse
	if err := json.NewDecoder(res.Body).Decode(&resp); err != nil {
		t.Fatalf("failed to decode response: %v", err)
	}

	if !strings.Contains(resp.SpeechReadyDelta, "HogQL") {
		t.Errorf("expected speech delta to mention HogQL, got: %s", resp.SpeechReadyDelta)
	}
}

func TestHandleToolExecution_InvalidJSON(t *testing.T) {
	router := NewDualChannelRouter(nil, nil, "", "", "")

	req := httptest.NewRequest(http.MethodPost, "/api/tools/execute", bytes.NewReader([]byte("invalid json")))
	w := httptest.NewRecorder()

	router.HandleToolExecution(w, req)

	if w.Result().StatusCode != http.StatusBadRequest {
		t.Fatalf("expected status 400 Bad Request, got %d", w.Result().StatusCode)
	}
}

func TestHandleToolExecution_MethodNotAllowed(t *testing.T) {
	router := NewDualChannelRouter(nil, nil, "", "", "")

	req := httptest.NewRequest(http.MethodGet, "/api/tools/execute", nil)
	w := httptest.NewRecorder()

	router.HandleToolExecution(w, req)

	if w.Result().StatusCode != http.StatusMethodNotAllowed {
		t.Fatalf("expected status 405 Method Not Allowed, got %d", w.Result().StatusCode)
	}
}

func TestHandleFiller(t *testing.T) {
	router := NewDualChannelRouter(nil, nil, "", "", "")

	req := httptest.NewRequest(http.MethodGet, "/api/tools/filler", nil)
	w := httptest.NewRecorder()

	router.HandleFiller(w, req)

	if w.Result().StatusCode != http.StatusOK {
		t.Fatalf("expected status 200 OK, got %d", w.Result().StatusCode)
	}

	var fillers map[string]string
	if err := json.NewDecoder(w.Result().Body).Decode(&fillers); err != nil {
		t.Fatalf("failed to decode filler response: %v", err)
	}

	if fillers["filler"] != "Checking the checkout funnel for you..." {
		t.Errorf("unexpected filler phrase: %s", fillers["filler"])
	}
}

func TestHandleFiller_Spanish(t *testing.T) {
	router := NewDualChannelRouter(nil, nil, "", "", "")

	req := httptest.NewRequest(http.MethodGet, "/api/tools/filler?lang=es", nil)
	w := httptest.NewRecorder()

	router.HandleFiller(w, req)

	if w.Result().StatusCode != http.StatusOK {
		t.Fatalf("expected status 200 OK, got %d", w.Result().StatusCode)
	}

	var fillers map[string]string
	if err := json.NewDecoder(w.Result().Body).Decode(&fillers); err != nil {
		t.Fatalf("failed to decode filler response: %v", err)
	}

	if fillers["filler"] != "Consultando las métricas en PostHog..." {
		t.Errorf("unexpected Spanish filler phrase: %s", fillers["filler"])
	}
}

func TestHandleToolExecution_Spanish(t *testing.T) {
	router := NewDualChannelRouter(nil, nil, "", "", "")

	// 1. Funnel ES
	reqPayload := ToolExecutionRequest{
		RoomName:  "test-room",
		SessionID: "test-session-es",
		Tool:      "query_funnel",
		Lang:      "es",
		Args:      map[string]interface{}{},
	}
	body, _ := json.Marshal(reqPayload)
	req := httptest.NewRequest(http.MethodPost, "/api/tools/funnel", bytes.NewReader(body))
	w := httptest.NewRecorder()
	router.HandleToolExecution(w, req)

	var resp ToolExecutionResponse
	_ = json.NewDecoder(w.Result().Body).Decode(&resp)
	if !strings.Contains(resp.SpeechReadyDelta, "embudo de pago") {
		t.Errorf("expected Spanish funnel delta, got: %s", resp.SpeechReadyDelta)
	}

	// 2. Errors ES
	reqPayload = ToolExecutionRequest{
		RoomName:  "test-room",
		SessionID: "test-session-es",
		Tool:      "query_errors",
		Args: map[string]interface{}{
			"lang": "es",
		},
	}
	body, _ = json.Marshal(reqPayload)
	req = httptest.NewRequest(http.MethodPost, "/api/tools/execute", bytes.NewReader(body))
	w = httptest.NewRecorder()
	router.HandleToolExecution(w, req)

	resp = ToolExecutionResponse{}
	_ = json.NewDecoder(w.Result().Body).Decode(&resp)
	if !strings.Contains(resp.SpeechReadyDelta, "errores de servidor") {
		t.Errorf("expected Spanish errors delta, got: %s", resp.SpeechReadyDelta)
	}

	// 3. Retention ES
	reqPayload = ToolExecutionRequest{
		RoomName:  "test-room",
		SessionID: "test-session-es",
		Tool:      "query_retention",
		Lang:      "es",
	}
	body, _ = json.Marshal(reqPayload)
	req = httptest.NewRequest(http.MethodPost, "/api/tools/execute", bytes.NewReader(body))
	w = httptest.NewRecorder()
	router.HandleToolExecution(w, req)

	resp = ToolExecutionResponse{}
	_ = json.NewDecoder(w.Result().Body).Decode(&resp)
	if !strings.Contains(resp.SpeechReadyDelta, "retención de usuarios") {
		t.Errorf("expected Spanish retention delta, got: %s", resp.SpeechReadyDelta)
	}

	// 4. HogQL ES
	reqPayload = ToolExecutionRequest{
		RoomName:  "test-room",
		SessionID: "test-session-es",
		Tool:      "query_hogql",
		Lang:      "es",
	}
	body, _ = json.Marshal(reqPayload)
	req = httptest.NewRequest(http.MethodPost, "/api/tools/hogql", bytes.NewReader(body))
	w = httptest.NewRecorder()
	router.HandleHogQL(w, req)

	resp = ToolExecutionResponse{}
	_ = json.NewDecoder(w.Result().Body).Decode(&resp)
	if !strings.Contains(resp.SpeechReadyDelta, "consulta HogQL") {
		t.Errorf("expected Spanish HogQL delta, got: %s", resp.SpeechReadyDelta)
	}
}

type roundTripFunc func(*http.Request) (*http.Response, error)

func (f roundTripFunc) RoundTrip(req *http.Request) (*http.Response, error) {
	return f(req)
}

func TestHandleToolExecution_QueryHogQL_LivePostHogAPI(t *testing.T) {
	var gotAuth string
	var gotURL string

	router := NewDualChannelRouter(nil, nil, "https://us.i.posthog.com", "4242", "phx_live_test_key")
	router.httpClient = &http.Client{
		Transport: roundTripFunc(func(r *http.Request) (*http.Response, error) {
			gotAuth = r.Header.Get("Authorization")
			gotURL = r.URL.String()
			bodyBytes, _ := json.Marshal(map[string]interface{}{
				"columns": []string{"event", "total"},
				"results": [][]interface{}{
					{"$pageview", 9100},
					{"checkout_completed", 412},
				},
			})
			return &http.Response{
				StatusCode: http.StatusOK,
				Header:     http.Header{"Content-Type": []string{"application/json"}},
				Body:       io.NopCloser(bytes.NewReader(bodyBytes)),
			}, nil
		}),
	}

	reqPayload := ToolExecutionRequest{
		RoomName:  "test-room",
		SessionID: "test-session-live-hogql",
		Tool:      "query_hogql",
		Args: map[string]interface{}{
			"query": "SELECT event, count() AS total FROM events LIMIT 2",
		},
	}
	body, _ := json.Marshal(reqPayload)

	req := httptest.NewRequest(http.MethodPost, "/api/tools/hogql", bytes.NewReader(body))
	w := httptest.NewRecorder()
	router.HandleHogQL(w, req)

	if w.Result().StatusCode != http.StatusOK {
		t.Fatalf("expected status 200 OK, got %d", w.Result().StatusCode)
	}
	if gotAuth != "Bearer phx_live_test_key" {
		t.Errorf("expected Bearer auth header, got %q", gotAuth)
	}
	if gotURL != "https://us.posthog.com/api/projects/4242/query/" {
		t.Errorf("expected normalized PostHog Query API URL, got %q", gotURL)
	}

	var resp ToolExecutionResponse
	if err := json.NewDecoder(w.Result().Body).Decode(&resp); err != nil {
		t.Fatalf("failed to decode response: %v", err)
	}
	if !strings.Contains(resp.SpeechReadyDelta, "returned 2 rows") {
		t.Errorf("expected live row count in speech delta, got: %s", resp.SpeechReadyDelta)
	}
}

func TestNormalizePostHogQueryHost(t *testing.T) {
	if got := normalizePostHogQueryHost("https://us.i.posthog.com/"); got != "https://us.posthog.com" {
		t.Errorf("expected https://us.posthog.com, got %s", got)
	}
	if got := normalizePostHogQueryHost("https://eu.i.posthog.com"); got != "https://eu.posthog.com" {
		t.Errorf("expected https://eu.posthog.com, got %s", got)
	}
}

func TestHandleToolExecution_QueryHogQL_CapsWebRTCRows(t *testing.T) {
	manyRows := make([][]interface{}, 40)
	for i := range manyRows {
		manyRows[i] = []interface{}{"event_name", i}
	}

	router := NewDualChannelRouter(nil, nil, "https://us.posthog.com", "4242", "phx_live_test_key")
	router.httpClient = &http.Client{
		Transport: roundTripFunc(func(r *http.Request) (*http.Response, error) {
			bodyBytes, _ := json.Marshal(map[string]interface{}{
				"columns": []string{"event", "n"},
				"results": manyRows,
			})
			return &http.Response{
				StatusCode: http.StatusOK,
				Header:     http.Header{"Content-Type": []string{"application/json"}},
				Body:       io.NopCloser(bytes.NewReader(bodyBytes)),
			}, nil
		}),
	}

	reqPayload := ToolExecutionRequest{
		RoomName:  "test-room",
		SessionID: "test-session-cap",
		Tool:      "query_hogql",
	}
	body, _ := json.Marshal(reqPayload)
	req := httptest.NewRequest(http.MethodPost, "/api/tools/hogql", bytes.NewReader(body))
	w := httptest.NewRecorder()
	router.HandleHogQL(w, req)

	if w.Result().StatusCode != http.StatusOK {
		t.Fatalf("expected status 200 OK, got %d", w.Result().StatusCode)
	}
	var resp ToolExecutionResponse
	if err := json.NewDecoder(w.Result().Body).Decode(&resp); err != nil {
		t.Fatalf("failed to decode response: %v", err)
	}
	if !strings.Contains(resp.SpeechReadyDelta, "returned 40 rows") {
		t.Errorf("expected total row count in speech delta, got: %s", resp.SpeechReadyDelta)
	}
	// Capped 25-row card should remain compact (< 1500 bytes)
	if resp.CardBytes <= 0 || resp.CardBytes >= 1500 {
		t.Errorf("expected capped card bytes < 1500, got %d", resp.CardBytes)
	}
}

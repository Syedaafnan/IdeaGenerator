import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import AgentView from "../src/AgentView.jsx";
import ApprovalPanel from "../src/ApprovalPanel.jsx";
import App from "../src/App.jsx";
import Auth from "../src/Auth.jsx";
import Compare from "../src/Compare.jsx";
import Discover from "../src/Discover.jsx";
import History from "../src/History.jsx";
import IdeaCard from "../src/IdeaCard.jsx";
import ProfileForm from "../src/ProfileForm.jsx";
import Validate from "../src/Validate.jsx";
import VerdictCard, { insufficientReasons, unpack } from "../src/VerdictCard.jsx";
import { ApiError, api, getToken, setToken } from "../src/api.js";
import { streamEvents } from "../src/sse.js";

vi.mock("../src/api.js", async (importOriginal) => {
  const actual = await importOriginal();
  const names = [
    "login",
    "signup",
    "getProfile",
    "putProfile",
    "listIdeas",
    "saveIdea",
    "history",
    "compare",
    "startDiscover",
    "startValidate",
    "approval",
    "answers",
    "challenge",
    "whatif",
    "recordRun",
  ];
  return { ...actual, api: Object.fromEntries(names.map((n) => [n, vi.fn()])) };
});
vi.mock("../src/sse.js", () => ({ streamEvents: vi.fn() }));

beforeEach(() => {
  vi.clearAllMocks();
});

const evidence = [
  { evidence_id: "ev:hn:1", card_id: "hn:1", source: "hackernews", url: "https://hn/1", snippet: "How do I send invoice reminders?" },
];
const ideaItem = {
  idea: {
    idea_id: "idea-1",
    title: "Invoice helper: send reminders",
    description: "A focused tool",
    target_user: "freelancers",
    core_features: ["Handles: send reminders"],
    estimated_hours: 45,
  },
  fit_score: 0.52,
  niche_name: "invoice, freelance",
  reason: "Gap in invoice: 20 mentions against 4 launches.",
  gap_evidence_ids: ["ev:hn:1"],
  competitors: [{ evidence_id: "ev:gh:1", title: "InvoiceBot", url: "https://gh/1" }],
  objections: [{ dimension: "risk", text: "Risk: GDPR", accepted: true }],
  debate: [{ round: 1, action: "kept", note: "no objection strong enough" }],
  evidence,
};

const scores = [
  { dimension: "demand", score: 3.5, confidence: 0.8, evidence_ids: ["ev:hn:1", "ev:se:2"], rationale: "Recurring asks" },
  { dimension: "competition", score: 2, confidence: 0.6, evidence_ids: ["ev:gh:1"] },
  { dimension: "differentiation", abstained: true, score: null, confidence: 0, evidence_ids: [] },
  { dimension: "feasibility", score: 4, confidence: 0.9, evidence_ids: ["ev:p"] },
  { dimension: "risk", score: 3.5, confidence: 0.7, evidence_ids: ["ev:r"] },
  { dimension: "learning", score: 4.5, confidence: 0.7, evidence_ids: ["ev:l"] },
];
const goVerdict = {
  verdict: {
    verdict: "GO",
    score: 73.5,
    confidence: 0.74,
    borderline: false,
    explanation: "All gates pass.",
    gates: [
      { gate: "evidence", passed: true, detail: "4 sources on 3 platforms" },
      { gate: "feasibility", passed: true, detail: "" },
    ],
  },
  scores,
  version: 1,
  idea: { title: "Invoice helper" },
};

describe("Auth", () => {
  it("checks the email and password before calling the server", async () => {
    const user = userEvent.setup();
    render(<Auth onAuthed={vi.fn()} />);
    await user.type(screen.getByLabelText("Email"), "nope");
    await user.click(screen.getByRole("button", { name: "Log in" }));
    expect(screen.getByRole("alert")).toHaveTextContent("valid email");
    await user.click(screen.getByRole("button", { name: "Create an account" }));
    await user.clear(screen.getByLabelText("Email"));
    await user.type(screen.getByLabelText("Email"), "a@b.co");
    await user.type(screen.getByLabelText("Password"), "short");
    await user.click(screen.getByRole("button", { name: "Sign up" }));
    expect(screen.getByRole("alert")).toHaveTextContent("at least 8");
    expect(api.signup).not.toHaveBeenCalled();
  });

  it("stores the token and tells the app after a login", async () => {
    api.login.mockResolvedValue({ access_token: "tok-1" });
    const onAuthed = vi.fn();
    const user = userEvent.setup();
    render(<Auth onAuthed={onAuthed} />);
    await user.type(screen.getByLabelText("Email"), "a@b.co");
    await user.type(screen.getByLabelText("Password"), "correct-horse");
    await user.click(screen.getByRole("button", { name: "Log in" }));
    await waitFor(() => expect(onAuthed).toHaveBeenCalledWith("tok-1"));
    expect(getToken()).toBe("tok-1");
    expect(api.login).toHaveBeenCalledWith("a@b.co", "correct-horse");
  });

  it("shows what the server said when login fails", async () => {
    api.login.mockRejectedValue(new ApiError(401, "wrong email or password"));
    const user = userEvent.setup();
    render(<Auth onAuthed={vi.fn()} />);
    await user.type(screen.getByLabelText("Email"), "a@b.co");
    await user.type(screen.getByLabelText("Password"), "x");
    await user.click(screen.getByRole("button", { name: "Log in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("wrong email or password");
  });
});

describe("ProfileForm", () => {
  const profile = {
    version: 2,
    goal: "startup",
    weekly_hours: 8,
    weeks_available: 10,
    skills: ["python", "react"],
    interests: ["invoice"],
    compute: "laptop",
  };

  it("loads the profile and saves a new version with parsed lists", async () => {
    api.getProfile.mockResolvedValue(profile);
    api.putProfile.mockResolvedValue({ ...profile, version: 3 });
    const onSaved = vi.fn();
    const user = userEvent.setup();
    render(<ProfileForm onSaved={onSaved} />);
    expect(await screen.findByDisplayValue("python, react")).toBeInTheDocument();
    expect(screen.getByText(/about 80 hours/)).toBeInTheDocument();
    const skills = screen.getByLabelText(/Skills/);
    await user.clear(skills);
    await user.type(skills, "go, , rust ");
    await user.click(screen.getByRole("button", { name: "Save profile" }));
    expect(await screen.findByRole("status")).toHaveTextContent("version 3");
    expect(api.putProfile).toHaveBeenCalledWith({
      goal: "startup",
      weekly_hours: 8,
      weeks_available: 10,
      skills: ["go", "rust"],
      interests: ["invoice"],
      compute: "laptop",
    });
    expect(onSaved).toHaveBeenCalled();
  });

  it("starts empty when there is no profile yet", async () => {
    api.getProfile.mockRejectedValue(new ApiError(404, "no profile"));
    render(<ProfileForm />);
    expect(await screen.findByRole("form", { name: "Profile" })).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("refuses impossible hours", async () => {
    api.getProfile.mockRejectedValue(new ApiError(404, "no profile"));
    const user = userEvent.setup();
    render(<ProfileForm />);
    const hours = await screen.findByLabelText("Hours per week");
    await user.clear(hours);
    await user.type(hours, "500");
    await user.click(screen.getByRole("button", { name: "Save profile" }));
    expect(screen.getByRole("alert")).toHaveTextContent("between 1 and 168");
    expect(api.putProfile).not.toHaveBeenCalled();
  });
});

describe("AgentView", () => {
  it("lists each step with its agent and adds up the cost", () => {
    const events = [
      { seq: 1, type: "step", agent: "ideator", data: { detail: "3 ideas drafted" } },
      { seq: 2, type: "tool_call", agent: "gap_analyst", data: { name: "kb.search", summary: "invoice" } },
      { seq: 3, type: "cost", agent: null, data: { cost_usd: 0.01 } },
      { seq: 4, type: "cost", agent: null, data: { cost_usd: 0.02 } },
    ];
    render(<AgentView events={events} status="running" />);
    expect(screen.getByText("3 ideas drafted")).toBeInTheDocument();
    expect(screen.getByText("kb.search invoice")).toBeInTheDocument();
    expect(screen.getByText("ideator")).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("Agents are working");
    expect(screen.getByRole("status")).toHaveTextContent("$0.0300");
  });

  it("says so when nothing happened yet", () => {
    render(<AgentView events={[]} status="starting" />);
    expect(screen.getByText("Nothing yet.")).toBeInTheDocument();
  });
});

describe("ApprovalPanel", () => {
  const request = { reason: "Deep search over 3 sources", extra_usd: 0.75 };

  it("states the cost and sends the decision", async () => {
    api.approval.mockResolvedValue({});
    const onAnswered = vi.fn();
    const user = userEvent.setup();
    render(<ApprovalPanel runId="r1" request={request} onAnswered={onAnswered} />);
    expect(screen.getByText("Deep search over 3 sources")).toBeInTheDocument();
    expect(screen.getByText("$0.75")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Approve" }));
    await waitFor(() => expect(onAnswered).toHaveBeenCalledWith(true));
    expect(api.approval).toHaveBeenCalledWith("r1", true);
  });

  it("can decline, and shows an error if the answer is lost", async () => {
    api.approval.mockRejectedValue(new ApiError(502, "orchestrator service unavailable"));
    const user = userEvent.setup();
    render(<ApprovalPanel runId="r1" request={request} />);
    await user.click(screen.getByRole("button", { name: "Decline" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("unavailable");
    expect(api.approval).toHaveBeenCalledWith("r1", false);
  });
});

describe("IdeaCard", () => {
  it("shows the idea and reveals evidence, competitors and the debate", async () => {
    const user = userEvent.setup();
    render(<IdeaCard item={ideaItem} />);
    expect(screen.getByText("Invoice helper: send reminders")).toBeInTheDocument();
    expect(screen.getByText("fit 52%")).toBeInTheDocument();
    expect(screen.queryByText("Evidence behind the gap")).toBeNull();
    await user.click(screen.getByRole("button", { name: /Show evidence/ }));
    expect(screen.getByRole("link", { name: "hackernews" })).toHaveAttribute("href", "https://hn/1");
    expect(screen.getByRole("link", { name: "InvoiceBot" })).toBeInTheDocument();
    expect(screen.getByText(/Round 1: kept/)).toBeInTheDocument();
  });

  it("hands the idea to Validate and can save it", async () => {
    api.saveIdea.mockResolvedValue({ version: 1 });
    const onValidate = vi.fn();
    const user = userEvent.setup();
    render(<IdeaCard item={ideaItem} onValidate={onValidate} />);
    await user.click(screen.getByRole("button", { name: "Validate this idea" }));
    expect(onValidate).toHaveBeenCalledWith(ideaItem);
    await user.click(screen.getByRole("button", { name: "Save idea" }));
    expect(await screen.findByRole("button", { name: "Saved as version 1" })).toBeDisabled();
    expect(api.saveIdea.mock.calls[0][0]).toMatchObject({ idea_id: "idea-1", target_user: "freelancers" });
  });
});

describe("VerdictCard", () => {
  it("shows the verdict, gates, six scores with evidence and stability", () => {
    render(<VerdictCard result={goVerdict} runId="r1" />);
    expect(screen.getByTestId("verdict")).toHaveTextContent("GO");
    expect(screen.getByText("Score 73.5 / 100")).toBeInTheDocument();
    expect(screen.getByText("Confidence 74%")).toBeInTheDocument();
    expect(screen.getByText("STABLE")).toBeInTheDocument();
    expect(screen.getByText(/4 sources on 3 platforms/)).toBeInTheDocument();
    const table = screen.getByRole("table");
    expect(within(table).getAllByRole("row")).toHaveLength(7);
    expect(within(table).getByText("ev:hn:1")).toBeInTheDocument();
    expect(within(table).getByText("abstained")).toBeInTheDocument();
    expect(within(table).getByText("Recurring asks")).toBeInTheDocument();
  });

  it("explains INSUFFICIENT EVIDENCE instead of guessing", () => {
    const result = {
      verdict: {
        verdict: "INSUFFICIENT EVIDENCE",
        confidence: 0.31,
        gates: [{ gate: "evidence", passed: false, detail: "Only 1 source on 1 platform." }],
      },
      scores: [{ dimension: "demand", abstained: true, score: null, evidence_ids: [] }],
    };
    render(<VerdictCard result={result} />);
    const box = screen.getByRole("region", { name: "Why there is not enough evidence" });
    expect(within(box).getByText("Only 1 source on 1 platform.")).toBeInTheDocument();
    expect(within(box).getByText(/No evidence was found for: Demand and pain/)).toBeInTheDocument();
    expect(within(box).getByText(/confidence is 31%/)).toBeInTheDocument();
    expect(screen.queryByText("Challenge")).toBeNull();
  });

  it("marks a borderline verdict and lists what flips it", () => {
    const result = {
      verdict: {
        verdict: "PIVOT",
        score: 69.9,
        confidence: 0.7,
        borderline: true,
        flips: [{ change: "Feasibility weight down 20 percent", verdict: "GO" }],
      },
      scores: [],
    };
    render(<VerdictCard result={result} />);
    expect(screen.getByText("BORDERLINE")).toBeInTheDocument();
    expect(screen.getByText(/Feasibility weight down 20 percent gives GO/)).toBeInTheDocument();
  });

  it("starts a challenge run with the claim, the score's evidence and the idea", async () => {
    api.challenge.mockResolvedValue({ run_id: "r2" });
    const onChallengeStarted = vi.fn();
    const idea = { title: "Invoice helper", description: "D", target_user: "U", core_features: [] };
    const user = userEvent.setup();
    render(
      <VerdictCard
        result={goVerdict}
        runId="r1"
        idea={idea}
        ideaId="idea-7"
        onChallengeStarted={onChallengeStarted}
      />,
    );
    await user.click(screen.getAllByRole("button", { name: "Challenge" })[0]);
    await user.type(
      screen.getByLabelText(/Which claim about Demand and pain/),
      "nobody asks for this",
    );
    const form = screen.getByRole("form", { name: "Challenge a claim" });
    await user.click(within(form).getByRole("button", { name: "Challenge" }));
    expect(await screen.findByRole("status")).toHaveTextContent("re-checking your claim");
    expect(api.challenge).toHaveBeenCalledWith("r1", {
      claim: "nobody asks for this",
      dimension: "demand",
      evidence_ids: ["ev:hn:1", "ev:se:2"],
      idea,
      idea_id: "idea-7",
    });
    expect(onChallengeStarted).toHaveBeenCalledWith("r2");
  });

  it("hides the challenge buttons when there is no idea to re-check", () => {
    render(<VerdictCard result={goVerdict} runId="r1" />);
    expect(screen.queryByRole("button", { name: "Challenge" })).toBeNull();
  });

  it("shows a challenge error without losing the card", async () => {
    api.challenge.mockRejectedValue(new ApiError(502, "orchestrator service unavailable"));
    const user = userEvent.setup();
    render(<VerdictCard result={goVerdict} runId="r1" idea={{ title: "T" }} />);
    await user.click(screen.getAllByRole("button", { name: "Challenge" })[0]);
    await user.type(screen.getByLabelText(/Which claim/), "x");
    const form = screen.getByRole("form", { name: "Challenge a claim" });
    await user.click(within(form).getByRole("button", { name: "Challenge" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("unavailable");
    expect(screen.getByTestId("verdict")).toBeInTheDocument();
  });

  it("offers the what-if change and sends the student back to edit the idea", async () => {
    const onEdit = vi.fn();
    const withWhatIf = {
      ...goVerdict,
      verdict: {
        ...goVerdict.verdict,
        what_if: {
          dimension: "competition",
          from_score: 2,
          to_score: 3,
          resulting_verdict: "GO",
          resulting_score: 73.5,
        },
      },
    };
    const user = userEvent.setup();
    render(<VerdictCard result={withWhatIf} runId="r1" onEdit={onEdit} />);
    expect(screen.getByText(/Raise Competition from 2 to 3/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /compute version 2/ }));
    expect(onEdit).toHaveBeenCalled();
  });

  it("links evidence ids to their cards and shows cache hits", () => {
    const result = {
      ...goVerdict,
      from_cache: true,
      evidence: [{ evidence_id: "ev:hn:1", url: "https://hn/1", snippet: "How do I send" }],
    };
    render(<VerdictCard result={result} />);
    expect(screen.getByText("From cache")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "ev:hn:1" })).toHaveAttribute("href", "https://hn/1");
    expect(screen.getByText("ev:se:2").closest("a")).toBeNull();
  });

  it("accepts a flat verdict object too", () => {
    const flat = { verdict: "NO-GO", score: 41, confidence: 0.8, scores: [] };
    expect(unpack(flat).verdict.verdict).toBe("NO-GO");
    render(<VerdictCard result={flat} />);
    expect(screen.getByTestId("verdict")).toHaveTextContent("NO-GO");
  });

  it("builds reasons even when the server gave none", () => {
    expect(insufficientReasons({ explanation: "Too little data" }, [])).toEqual(["Too little data"]);
  });
});

describe("Discover", () => {
  it("starts a run, shows live steps, then the ideas and dropped ideas", async () => {
    api.startDiscover.mockResolvedValue({ run_id: "r1" });
    streamEvents.mockImplementation(async (id, onEvent) => {
      onEvent({ seq: 1, type: "step", agent: "ideator", data: { detail: "3 ideas drafted" } });
      onEvent({
        seq: 2,
        type: "result",
        data: {
          ranked: [ideaItem],
          dropped: [{ idea: { idea_id: "x", title: "Defeated idea" }, reason: "2 products cover it" }],
        },
      });
      onEvent({ seq: 3, type: "done", data: {} });
    });
    const user = userEvent.setup();
    render(<Discover onValidate={vi.fn()} goToProfile={vi.fn()} />);
    await user.type(screen.getByLabelText(/Niche/), "invoice");
    await user.click(screen.getByRole("button", { name: "Find ideas" }));
    expect(await screen.findByText("Invoice helper: send reminders")).toBeInTheDocument();
    expect(api.startDiscover).toHaveBeenCalledWith({ max_ideas: 5, niche_hint: "invoice" });
    expect(screen.getByText("3 ideas drafted")).toBeInTheDocument();
    expect(screen.getByText("1 ideas were dropped")).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("Finished");
  });

  it("asks for the budget decision when the run needs one", async () => {
    api.startDiscover.mockResolvedValue({ run_id: "r1" });
    streamEvents.mockImplementation(async (id, onEvent) => {
      onEvent({ seq: 1, type: "approval_request", data: { reason: "Deep search", estimated_cost_usd: 0.5, budget_usd: 0.2 } });
    });
    const user = userEvent.setup();
    render(<Discover />);
    await user.click(screen.getByRole("button", { name: "Find ideas" }));
    expect(await screen.findByRole("alertdialog", { name: "Approval needed" })).toBeInTheDocument();
  });

  it("sends the student to the profile when none is saved", async () => {
    api.startDiscover.mockRejectedValue(new ApiError(409, "save a profile before starting a run"));
    const goToProfile = vi.fn();
    const user = userEvent.setup();
    render(<Discover goToProfile={goToProfile} />);
    await user.click(screen.getByRole("button", { name: "Find ideas" }));
    await user.click(await screen.findByRole("button", { name: "Set up your profile" }));
    expect(goToProfile).toHaveBeenCalled();
  });

  it("explains an empty result", async () => {
    api.startDiscover.mockResolvedValue({ run_id: "r1" });
    streamEvents.mockImplementation(async (id, onEvent) => {
      onEvent({ seq: 1, type: "result", data: { ranked: [], dropped: [], note: "No market gap with enough evidence" } });
      onEvent({ seq: 2, type: "done", data: {} });
    });
    const user = userEvent.setup();
    render(<Discover />);
    await user.click(screen.getByRole("button", { name: "Find ideas" }));
    expect(await screen.findByText(/No market gap with enough evidence/)).toBeInTheDocument();
  });
});

describe("Validate", () => {
  const fill = async (user) => {
    await user.type(screen.getByLabelText("Title"), "Invoice helper");
    await user.type(screen.getByLabelText("Description"), "Reminders for late invoices");
    await user.type(screen.getByLabelText("Who is it for?"), "freelancers");
  };

  it("needs the basics before it starts", async () => {
    const user = userEvent.setup();
    render(<Validate />);
    await user.click(screen.getByRole("button", { name: "Get a verdict" }));
    expect(screen.getByRole("alert")).toHaveTextContent("title, a description and a target user");
    expect(api.startValidate).not.toHaveBeenCalled();
  });

  it("sends the idea, asks the clarifying questions, then shows the verdict card", async () => {
    api.startValidate.mockResolvedValue({ run_id: "r9" });
    api.answers.mockResolvedValue({});
    streamEvents.mockImplementation(async (id, onEvent) => {
      onEvent({ seq: 1, type: "question", data: { questions: [{ id: "hours", text: "How many hours can you give?" }] } });
      onEvent({ seq: 2, type: "result", data: goVerdict });
      onEvent({ seq: 3, type: "done", data: {} });
    });
    const user = userEvent.setup();
    render(<Validate />);
    await fill(user);
    await user.type(screen.getByLabelText(/Core features/), "reminders{enter}export");
    await user.click(screen.getByRole("button", { name: "Get a verdict" }));
    expect(await screen.findByTestId("verdict")).toHaveTextContent("GO");
    expect(api.startValidate).toHaveBeenCalledWith({
      idea: { title: "Invoice helper", description: "Reminders for late invoices", target_user: "freelancers", core_features: ["reminders", "export"] },
    });
    await user.type(screen.getByLabelText("How many hours can you give?"), "40");
    await user.click(screen.getByRole("button", { name: "Send answers" }));
    await waitFor(() => expect(api.answers).toHaveBeenCalledWith("r9", { hours: "40" }));
  });

  it("saves a finished validation once and tells the student", async () => {
    api.startValidate.mockResolvedValue({ run_id: "r9" });
    api.recordRun.mockResolvedValue({ idea: { idea_id: "idea-77", version: 1 }, run: {} });
    streamEvents.mockImplementation(async (id, onEvent) => {
      onEvent({ seq: 1, type: "result", data: goVerdict });
      onEvent({ seq: 2, type: "done", data: {} });
    });
    const user = userEvent.setup();
    render(<Validate />);
    await fill(user);
    await user.click(screen.getByRole("button", { name: "Get a verdict" }));
    expect(await screen.findByTestId("verdict")).toHaveTextContent("GO");
    await waitFor(() => expect(api.recordRun).toHaveBeenCalledTimes(1));
    expect(api.recordRun).toHaveBeenCalledWith("r9", {
      idea: { title: "Invoice helper", description: "Reminders for late invoices", target_user: "freelancers", core_features: [] },
    });
    expect(await screen.findByTestId("saved-note")).toHaveTextContent("Saved to your history as version 1");
  });

  it("reuses the saved idea id so a second validation becomes version 2", async () => {
    api.startValidate.mockResolvedValueOnce({ run_id: "r1" }).mockResolvedValueOnce({ run_id: "r2" });
    api.recordRun
      .mockResolvedValueOnce({ idea: { idea_id: "idea-77", version: 1 }, run: {} })
      .mockResolvedValueOnce({ idea: { idea_id: "idea-77", version: 2 }, run: {} });
    streamEvents.mockImplementation(async (id, onEvent) => {
      onEvent({ seq: 1, type: "result", data: goVerdict });
      onEvent({ seq: 2, type: "done", data: {} });
    });
    const user = userEvent.setup();
    render(<Validate />);
    await fill(user);
    await user.click(screen.getByRole("button", { name: "Get a verdict" }));
    await waitFor(() => expect(api.recordRun).toHaveBeenCalledTimes(1));
    await user.type(screen.getByLabelText("Description"), " and a weekly report");
    await user.click(screen.getByRole("button", { name: "Get a verdict" }));
    await waitFor(() => expect(api.startValidate).toHaveBeenCalledTimes(2));
    expect(api.startValidate.mock.calls[1][0].idea_id).toBe("idea-77");
    await waitFor(() => expect(api.recordRun).toHaveBeenCalledTimes(2));
    expect(api.recordRun.mock.calls[1][1].idea_id).toBe("idea-77");
    expect(await screen.findByTestId("saved-note")).toHaveTextContent("version 2");
  });

  it("shows a save problem without losing the verdict", async () => {
    api.startValidate.mockResolvedValue({ run_id: "r9" });
    api.recordRun.mockRejectedValue(new ApiError(422, "bad idea"));
    streamEvents.mockImplementation(async (id, onEvent) => {
      onEvent({ seq: 1, type: "result", data: goVerdict });
      onEvent({ seq: 2, type: "done", data: {} });
    });
    const user = userEvent.setup();
    render(<Validate />);
    await fill(user);
    await user.click(screen.getByRole("button", { name: "Get a verdict" }));
    expect(await screen.findByTestId("verdict")).toHaveTextContent("GO");
    expect(await screen.findByTestId("saved-note")).toHaveTextContent("Could not save this run to your history");
  });

  it("insists that every question is answered", async () => {
    api.startValidate.mockResolvedValue({ run_id: "r9" });
    streamEvents.mockImplementation(async (id, onEvent) => {
      onEvent({ seq: 1, type: "question", data: { questions: [{ id: "q1", text: "Team size?" }] } });
    });
    const user = userEvent.setup();
    render(<Validate />);
    await fill(user);
    await user.click(screen.getByRole("button", { name: "Get a verdict" }));
    await user.click(await screen.findByRole("button", { name: "Send answers" }));
    expect(screen.getAllByRole("alert").some((a) => /answer every question/.test(a.textContent))).toBe(true);
    expect(api.answers).not.toHaveBeenCalled();
  });

  it("says plainly when the orchestrator is not available", async () => {
    api.startValidate.mockRejectedValue(new ApiError(501, "Validate needs the orchestrator"));
    const user = userEvent.setup();
    render(<Validate />);
    await fill(user);
    await user.click(screen.getByRole("button", { name: "Get a verdict" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("orchestrator service, which is not running yet");
  });

  it("is prefilled with an idea from Discover and keeps its id", async () => {
    api.startValidate.mockResolvedValue({ run_id: "r9" });
    streamEvents.mockResolvedValue(undefined);
    const user = userEvent.setup();
    render(<Validate initialIdea={ideaItem.idea} />);
    expect(screen.getByLabelText("Title")).toHaveValue("Invoice helper: send reminders");
    expect(screen.getByLabelText("Estimated hours (optional)")).toHaveValue(45);
    await user.click(screen.getByRole("button", { name: "Get a verdict" }));
    await waitFor(() => expect(api.startValidate).toHaveBeenCalled());
    expect(api.startValidate.mock.calls[0][0].idea_id).toBe("idea-1");
    expect(api.startValidate.mock.calls[0][0].idea.estimated_hours).toBe(45);
  });
});

describe("History and Compare", () => {
  it("lists past runs with their verdicts", async () => {
    api.history.mockResolvedValue([
      { run_id: "a", mode: "validate", idea_title: "Invoice helper", verdict: "GO", score: 73.5, profile_version: 2, created_at: "2026-11-28T10:00:00Z", status: "completed" },
      { run_id: "b", mode: "discover", idea_id: null, idea_title: null, verdict: null, score: null, profile_version: 1, created_at: "2026-11-27T10:00:00Z", status: "running" },
    ]);
    render(<History />);
    expect(await screen.findByText("Invoice helper")).toBeInTheDocument();
    expect(screen.getByText("GO")).toBeInTheDocument();
    expect(screen.getByText("73.5")).toBeInTheDocument();
    expect(screen.getByText("running")).toBeInTheDocument();
  });

  it("explains an empty history and a failure", async () => {
    api.history.mockResolvedValueOnce([]);
    const { unmount } = render(<History />);
    expect(await screen.findByText(/No runs yet/)).toBeInTheDocument();
    unmount();
    api.history.mockRejectedValueOnce(new ApiError(502, "profile service unavailable"));
    render(<History />);
    expect(await screen.findByRole("alert")).toHaveTextContent("unavailable");
  });

  it("compares two ideas on all six dimensions", async () => {
    api.listIdeas.mockResolvedValue([
      { idea_id: "a", idea: { title: "Idea A" } },
      { idea_id: "b", idea: { title: "Idea B" } },
    ]);
    api.compare.mockResolvedValue({
      a: { idea_id: "a", version: 1, title: "Idea A" },
      b: { idea_id: "b", version: 1, title: "Idea B" },
      dimensions: [
        { dimension: "demand", a: { score: 4 }, b: { score: 3 }, delta: 1 },
        { dimension: "risk", a: { score: 2 }, b: null, delta: null },
      ],
    });
    const user = userEvent.setup();
    render(<Compare />);
    await user.selectOptions(await screen.findByLabelText("First idea"), "a");
    await user.click(screen.getByRole("button", { name: "Compare" }));
    expect(screen.getByRole("alert")).toHaveTextContent("two different ideas");
    await user.selectOptions(screen.getByLabelText("Second idea"), "b");
    await user.click(screen.getByRole("button", { name: "Compare" }));
    expect(await screen.findByText("+1.0")).toBeInTheDocument();
    expect(api.compare).toHaveBeenCalledWith("a", "b");
    expect(screen.getAllByText("n/a").length).toBeGreaterThanOrEqual(2);
  });

  it("asks for two saved ideas first", async () => {
    api.listIdeas.mockResolvedValue([{ idea_id: "a", idea: { title: "Only one" } }]);
    render(<Compare />);
    expect(await screen.findByText(/at least two ideas/)).toBeInTheDocument();
  });
});

describe("App", () => {
  it("shows the login form without a token", () => {
    render(<App />);
    expect(screen.getByRole("form", { name: "Log in" })).toBeInTheDocument();
    expect(screen.queryByRole("navigation")).toBeNull();
  });

  it("shows the five pages when logged in, and logs out", async () => {
    setToken("tok");
    api.getProfile.mockResolvedValue(null);
    const user = userEvent.setup();
    render(<App />);
    const nav = screen.getByRole("navigation", { name: "Main" });
    expect(within(nav).getAllByRole("button").map((b) => b.textContent)).toEqual(["Discover", "Validate", "Profile", "History", "Compare"]);
    expect(screen.getByRole("form", { name: "Discover ideas" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Log out" }));
    expect(getToken()).toBeNull();
    expect(screen.getByRole("form", { name: "Log in" })).toBeInTheDocument();
  });

  it("returns to the login form when the session expires", async () => {
    setToken("tok");
    render(<App />);
    expect(screen.getByRole("navigation", { name: "Main" })).toBeInTheDocument();
    window.dispatchEvent(new Event("auth-expired"));
    expect(await screen.findByRole("form", { name: "Log in" })).toBeInTheDocument();
  });

  it("opens Validate with the idea picked in Discover", async () => {
    setToken("tok");
    api.startDiscover.mockResolvedValue({ run_id: "r1" });
    streamEvents.mockImplementation(async (id, onEvent) => {
      onEvent({ seq: 1, type: "result", data: { ranked: [ideaItem], dropped: [] } });
      onEvent({ seq: 2, type: "done", data: {} });
    });
    const user = userEvent.setup();
    render(<App />);
    await user.click(screen.getByRole("button", { name: "Find ideas" }));
    await user.click(await screen.findByRole("button", { name: "Validate this idea" }));
    expect(await screen.findByRole("form", { name: "Validate an idea" })).toBeInTheDocument();
    expect(screen.getByLabelText("Title")).toHaveValue("Invoice helper: send reminders");
  });
});

describe("flows with the orchestrator", () => {
  it("stops following the run when the student declines extra spending", async () => {
    api.startDiscover.mockResolvedValue({ run_id: "r1" });
    api.approval.mockResolvedValue({ status: "declined" });
    streamEvents.mockImplementation(async (id, onEvent) => {
      onEvent({
        seq: 1,
        type: "approval_request",
        data: { reason: "Deep search", extra_usd: 1 },
      });
    });
    const user = userEvent.setup();
    render(<Discover />);
    await user.click(screen.getByRole("button", { name: "Find ideas" }));
    await user.click(await screen.findByRole("button", { name: "Decline" }));
    expect(await screen.findByText(/Stopped. Nothing more was spent./)).toBeInTheDocument();
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(api.approval).toHaveBeenCalledWith("r1", false);
  });

  it("shows an idea the orchestrator already validated, with its verdict", () => {
    const item = {
      idea: ideaItem.idea,
      run_id: "r1.1",
      state: "done",
      verdict: { verdict: "PIVOT", score: 61.2, confidence: 0.6 },
      error: null,
    };
    render(<IdeaCard item={item} onValidate={vi.fn()} />);
    expect(screen.getByText("PIVOT 61")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Open in Validate" })).toBeInTheDocument();
    expect(screen.queryByText(/^fit /)).toBeNull();
    expect(screen.queryByRole("button", { name: /Show evidence/ })).toBeNull();
  });

  it("says when one idea could not be validated", () => {
    const item = { idea: ideaItem.idea, verdict: null, error: "validators down" };
    render(<IdeaCard item={item} />);
    expect(screen.getByRole("alert")).toHaveTextContent("Could not be validated: validators down");
  });

  it("sends the cost limit with the idea and checks it", async () => {
    api.startValidate.mockResolvedValue({ run_id: "r9" });
    streamEvents.mockResolvedValue(undefined);
    const user = userEvent.setup();
    render(<Validate initialIdea={ideaItem.idea} />);
    await user.click(screen.getByText("Cost limit (optional)"));
    await user.type(screen.getByLabelText("Budget in USD"), "-1");
    await user.click(screen.getByRole("button", { name: "Get a verdict" }));
    expect(screen.getByRole("alert")).toHaveTextContent("cost limit must be above 0");
    expect(api.startValidate).not.toHaveBeenCalled();
    await user.clear(screen.getByLabelText("Budget in USD"));
    await user.type(screen.getByLabelText("Budget in USD"), "0.5");
    await user.type(screen.getByLabelText("Estimated cost in USD"), "0.8");
    await user.click(screen.getByRole("button", { name: "Get a verdict" }));
    await waitFor(() => expect(api.startValidate).toHaveBeenCalled());
    expect(api.startValidate.mock.calls[0][0]).toMatchObject({
      budget_usd: 0.5,
      estimated_cost_usd: 0.8,
      idea_id: "idea-1",
    });
  });

  it("follows the new run that a challenge starts", async () => {
    api.startValidate.mockResolvedValue({ run_id: "r1" });
    api.challenge.mockResolvedValue({ run_id: "r2" });
    streamEvents.mockImplementation(async (id, onEvent) => {
      if (id === "r1") {
        onEvent({ seq: 1, type: "result", data: goVerdict });
        onEvent({ seq: 2, type: "done", data: {} });
      } else {
        onEvent({ seq: 1, type: "step", agent: "challenge", data: { detail: "1 accepted" } });
      }
    });
    const user = userEvent.setup();
    render(<Validate initialIdea={ideaItem.idea} />);
    await user.click(screen.getByRole("button", { name: "Get a verdict" }));
    await user.click((await screen.findAllByRole("button", { name: "Challenge" }))[0]);
    await user.type(screen.getByLabelText(/Which claim/), "the demand is made up");
    const form = screen.getByRole("form", { name: "Challenge a claim" });
    await user.click(within(form).getByRole("button", { name: "Challenge" }));
    expect(await screen.findByText("1 accepted")).toBeInTheDocument();
    expect(streamEvents.mock.calls.map((c) => c[0])).toEqual(["r1", "r2"]);
    expect(api.challenge.mock.calls[0][1].idea.title).toBe("Invoice helper: send reminders");
    expect(api.challenge.mock.calls[0][1].idea_id).toBe("idea-1");
  });
});

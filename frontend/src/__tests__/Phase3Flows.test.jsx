import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

const mockLogin = vi.fn();
const mockRegister = vi.fn();
let mockUser = { user_id: 1, name: "Marketing User", role: "marketing_team", role_label: "Marketing Team", is_verified: true };

vi.mock("../AuthContext.jsx", () => ({
  useAuth: () => ({
    user: mockUser,
    loading: false,
    login: mockLogin,
    register: mockRegister,
    logout: vi.fn(),
  }),
}));

vi.mock("../api", () => ({
  default: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() },
  errorMessage: (e) => e?.message || "Error",
}));

import api from "../api";
import Login from "../pages/Login.jsx";
import Register from "../pages/Register.jsx";
import CampaignsPage from "../pages/CampaignsPage.jsx";
import InvitationsPage from "../pages/InvitationsPage.jsx";

describe("Phase 3 UI & Cross-Role Flows", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockUser = { user_id: 1, name: "Marketing User", role: "marketing_team", role_label: "Marketing Team", is_verified: true };
  });

  it("renders one-click demo buttons on Login and triggers demo login", async () => {
    mockLogin.mockResolvedValue({});
    render(
      <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <Login />
      </MemoryRouter>
    );

    const btn = screen.getByRole("button", { name: /Try demo as Creator/i });
    fireEvent.click(btn);
    await waitFor(() => expect(mockLogin).toHaveBeenCalledWith("creator@creatoriq.com", "Demo@1234"));
  });

  it("allows selecting Marketing Team role on Register", () => {
    render(
      <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <Register />
      </MemoryRouter>
    );

    expect(screen.getByText(/Marketing Team/i)).toBeInTheDocument();
  });

  it("shows pending verification banner for unverified marketing_team on CampaignsPage", async () => {
    mockUser = { user_id: 2, name: "Brand", role: "marketing_team", role_label: "Marketing Team", is_verified: false };
    api.get.mockResolvedValue({ data: [] });

    render(
      <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <CampaignsPage />
      </MemoryRouter>
    );

    await waitFor(() => expect(screen.getByText(/Pending Admin Verification/i)).toBeInTheDocument());
  });

  it("renders creator campaign invites and agency consent requests on InvitationsPage", async () => {
    mockUser = { user_id: 3, name: "Creator", role: "creator", role_label: "Creator", is_verified: true };
    api.get.mockImplementation((url) => {
      if (url.includes("/campaigns/invites/me")) {
        return Promise.resolve({
          data: [{ invite_id: 10, campaign_id: 5, campaign_title: "Launch Deal", campaign_brief: "Brief", agreed_rate_inr: 15000, status: "pending" }],
        });
      }
      if (url.includes("/creators/me/agency-requests")) {
        return Promise.resolve({
          data: [{ agency_id: 2, agency_name: "Apex Agency", status: "requested", visibility_scopes: ["analytics", "campaigns", "revenue"] }],
        });
      }
      return Promise.resolve({ data: [] });
    });

    render(
      <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <InvitationsPage />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText("Launch Deal")).toBeInTheDocument();
      expect(screen.getByText("Apex Agency")).toBeInTheDocument();
    });
  });
});

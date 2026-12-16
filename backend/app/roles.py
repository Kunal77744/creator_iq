"""The four platform roles. Values are what is stored in users.role."""
CREATOR = "creator"
AGENCY = "agency"
MARKETING_TEAM = "marketing_team"
ADMIN = "admin"

# Human-readable display names for each role
ROLE_LABELS = {
    CREATOR: "Creator",
    AGENCY: "Agency",
    MARKETING_TEAM: "Marketing Team",
    ADMIN: "Administrator",
}
ALL_ROLES = tuple(ROLE_LABELS)

# Roles a person may pick at signup (admin is never self-registered; marketing_team starts unverified)
SIGNUP_ROLES = (CREATOR, AGENCY, MARKETING_TEAM)

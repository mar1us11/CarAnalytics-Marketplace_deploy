import { apiRequest } from "./api";

export async function registerUser(data) {
  return apiRequest("/users/register", {
    method: "POST",
    body: data,
    skipRefresh: true,
  });
}

export async function loginUser(data) {
  return apiRequest("/users/login", {
    method: "POST",
    body: data,
    skipRefresh: true,
  });
}

export async function getCurrentUser() {
  // Uses apiRequest so an expired short-lived access cookie automatically
  // refreshes via POST /users/refresh on page load.
  return apiRequest("/users/me");
}

export async function logoutUser() {
  return apiRequest("/users/logout", {
    method: "POST",
    skipRefresh: true,
  });
}

export async function logoutAllDevices() {
  return apiRequest("/users/logout-all", {
    method: "POST",
  });
}

export async function requestPasswordReset(email) {
  return apiRequest("/users/forgot-password", {
    method: "POST",
    body: { email },
    skipRefresh: true,
  });
}

export async function confirmPasswordReset({ token, new_password }) {
  return apiRequest("/users/reset-password", {
    method: "POST",
    body: { token, new_password },
    skipRefresh: true,
  });
}

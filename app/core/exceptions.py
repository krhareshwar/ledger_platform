class AppError(Exception):
    """Base class for expected failures that are safe to show to clients."""

    status_code = 400
    code = "INVALID_REQUEST"
    message = "The request is invalid."

    def __init__(self) -> None:
        super().__init__(self.message)


class AuthenticationError(AppError):
    status_code = 401
    code = "AUTHENTICATION_FAILED"
    message = "Authentication is required or the token is no longer valid."


class InvalidCredentialsError(AuthenticationError):
    code = "INVALID_CREDENTIALS"
    message = "The email or password is incorrect."


class InvalidRefreshTokenError(AuthenticationError):
    code = "INVALID_REFRESH_TOKEN"
    message = "The refresh token is invalid, expired or revoked."


class ForbiddenError(AppError):
    status_code = 403
    code = "FORBIDDEN"
    message = "You do not have permission to do this."


class DuplicateEmailError(AppError):
    status_code = 409
    code = "DUPLICATE_EMAIL"
    message = "An account with this email already exists."


class UserNotFoundError(AppError):
    status_code = 404
    code = "USER_NOT_FOUND"
    message = "The user was not found."


class RateLimitError(AppError):
    status_code = 429
    code = "RATE_LIMIT_EXCEEDED"
    message = "Too many requests. Please wait and try again."


class ServiceUnavailableError(AppError):
    status_code = 503
    code = "SERVICE_UNAVAILABLE"
    message = "The service is temporarily unavailable."


class AccountNotFoundError(AppError):
    status_code = 404
    code = "ACCOUNT_NOT_FOUND"
    message = "The account was not found."


class AccountAlreadyExistsError(AppError):
    status_code = 409
    code = "ACCOUNT_ALREADY_EXISTS"
    message = "This user already has an account."


class ImmutableAccountFieldError(AppError):
    status_code = 409
    code = "IMMUTABLE_FIELD"
    message = "This account field cannot be changed."


class AccountAlreadyOwnedError(AppError):
    status_code = 409
    code = "ACCOUNT_ALREADY_OWNED"
    message = "The account already has an owner."


class PaymentNotFoundError(AppError):
    status_code = 404
    code = "PAYMENT_NOT_FOUND"
    message = "The payment was not found."


class AccountInactiveError(AppError):
    status_code = 409
    code = "ACCOUNT_INACTIVE"
    message = "Both accounts must be active."


class InsufficientFundsError(AppError):
    status_code = 422
    code = "INSUFFICIENT_FUNDS"
    message = "Insufficient account balance."


class SameAccountError(AppError):
    status_code = 422
    code = "SAME_ACCOUNT"
    message = "Sender and receiver must be different accounts."


class CurrencyMismatchError(AppError):
    status_code = 422
    code = "UNSUPPORTED_CURRENCY"
    message = "The currency does not match both accounts."


class BalanceLimitError(AppError):
    status_code = 422
    code = "INVALID_AMOUNT"
    message = "The amount would exceed a balance limit."


class InvalidIdempotencyKeyError(AppError):
    code = "INVALID_IDEMPOTENCY_KEY"
    message = "Idempotency-Key must be a UUID issued by POST /api/v1/idempotency-keys."


class UnknownIdempotencyKeyError(AppError):
    code = "UNKNOWN_IDEMPOTENCY_KEY"
    message = "This Idempotency-Key was not issued to you or has been purged."


class ExpiredIdempotencyKeyError(AppError):
    code = "IDEMPOTENCY_KEY_EXPIRED"
    message = "This unused Idempotency-Key has expired. Request a new one."


class IdempotencyConflictError(AppError):
    status_code = 409
    code = "IDEMPOTENCY_CONFLICT"
    message = "This Idempotency-Key was already used with a different request."

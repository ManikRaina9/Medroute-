from fastapi import APIRouter, Depends
from app.models.user import User
from app.auth.dependencies import require_role

router = APIRouter(prefix="/protected", tags=["Protected Routes"])


@router.get("/admin-only")
def admin_only_endpoint(current_user: User = Depends(require_role("admin"))):
    """Endpoint accessible only to admin role."""
    return {
        "message": "Admin access granted",
        "user_email": current_user.email,
        "role": current_user.role,
    }


@router.get("/ngo-only")
def ngo_only_endpoint(current_user: User = Depends(require_role("ngo"))):
    """Endpoint accessible only to ngo role."""
    return {
        "message": "NGO access granted",
        "user_email": current_user.email,
        "role": current_user.role,
    }


@router.get("/donor-only")
def donor_only_endpoint(current_user: User = Depends(require_role("donor"))):
    """Endpoint accessible only to donor role."""
    return {
        "message": "Donor access granted",
        "user_email": current_user.email,
        "role": current_user.role,
    }


@router.get("/receiver-only")
def receiver_only_endpoint(current_user: User = Depends(require_role("receiver"))):
    """Endpoint accessible only to receiver role."""
    return {
        "message": "Receiver access granted",
        "user_email": current_user.email,
        "role": current_user.role,
    }


@router.get("/ngo-or-admin")
def ngo_or_admin_endpoint(current_user: User = Depends(require_role("ngo", "admin"))):
    """Endpoint accessible to either ngo or admin roles."""
    return {
        "message": "NGO or Admin access granted",
        "user_email": current_user.email,
        "role": current_user.role,
    }

import requests
import json
import time

BASE_URL = "http://localhost:8080"

def test_api():
    print("🧪 Testing Data Analyst API...")
    
    # Test health check
    response = requests.get(f"{BASE_URL}/health")
    assert response.status_code == 200
    print("✅ Health check passed")
    
    # Test user registration
    user_data = {
        "username": "testuser",
        "email": "test@example.com",
        "password": "testpassword123"
    }
    
    response = requests.post(f"{BASE_URL}/auth/register", json=user_data)
    if response.status_code == 200:
        print("✅ User registration passed")
    elif response.status_code == 400 and "already registered" in response.text:
        print("ℹ️  User already exists")
    else:
        print(f"❌ Registration failed: {response.text}")
        return
    
    # Test login
    login_data = {
        "username": "testuser",
        "password": "testpassword123"
    }
    
    response = requests.post(f"{BASE_URL}/auth/login", json=login_data)
    assert response.status_code == 200
    token = response.json()["access_token"]
    print("✅ Login passed")
    
    # Set headers for authenticated requests
    headers = {"Authorization": f"Bearer {token}"}
    
    # Test create collection
    collection_data = {
        "collection_name": f"test_collection_{int(time.time())}"
    }
    
    response = requests.post(f"{BASE_URL}/collections", json=collection_data, headers=headers)
    assert response.status_code == 200
    collection_id = response.json()["collection_id"]
    print("✅ Collection creation passed")
    
    # Test list collections
    response = requests.get(f"{BASE_URL}/collections", headers=headers)
    assert response.status_code == 200
    print("✅ List collections passed")
    
    # Test indexing status
    response = requests.get(f"{BASE_URL}/collections/{collection_id}/indexing-status", headers=headers)
    assert response.status_code == 200
    assert response.json()["status"] == "EMPTY"
    print("✅ Indexing status check passed")
    
    print("🎉 All API tests passed!")

if __name__ == "__main__":
    test_api()
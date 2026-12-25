    let editingUserOriginalData = {};

    function editUser(userId) {
      // 从页面中获取用户数据
      const userDataElement = document.getElementById('data-' + userId);
      const jsonStr = userDataElement.querySelector('pre').textContent;
      editingUserOriginalData = JSON.parse(jsonStr);

      document.getElementById('edit-user-id').value = userId;
      document.getElementById('edit-user-data').value = jsonStr;
      document.getElementById('editUserModal').classList.add('show');
    }

    function closeEditModal() {
      document.getElementById('editUserModal').classList.remove('show');
    }

    async function saveUserData(event) {
      event.preventDefault();

      const userId = document.getElementById('edit-user-id').value;
      const userDataStr = document.getElementById('edit-user-data').value;

      // Validate JSON
      try {
        const userData = JSON.parse(userDataStr);
        if (!userData || typeof userData !== 'object' || Array.isArray(userData)) {
          throw new Error('请输入 JSON 对象');
        }
        const changedFields = Object.fromEntries(
          Object.entries(userData).filter(([key, value]) =>
            !Object.prototype.hasOwnProperty.call(editingUserOriginalData, key) ||
            JSON.stringify(value) !== JSON.stringify(editingUserOriginalData[key])
          )
        );
        if (Object.keys(changedFields).length === 0) {
          closeEditModal();
          return;
        }

        if (!await confirmAction("保存账号更改？",Object.keys(changedFields).join("、"),"保存",false)) {
          return;
        }

        fetch('/admin/edit_user', {
          method: 'POST',
          headers: {'Content-Type': 'application/json','X-CSRFToken':window.JIETNG_ADMIN_CONFIG.csrfToken},
          body: JSON.stringify({
            user_id: userId,
            user_data: changedFields
          })
        })
        .then(res => res.json())
        .then(data => {
          if (data.success) {
            showToast('已保存账号更改');
            closeEditModal();
            loadUsers();
          } else {
            showToast('✗ ' + (data.message || '未知错误'));
          }
        })
        .catch(err => {
          showToast('✗ 网络错误 ' + err);
        });
      } catch (e) {
        showToast('❌ JSON 格式错误\n\n' + e.message);
      }
    }
